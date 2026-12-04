#!/usr/bin/env python3
"""从官方来源重建内置名录（维护者用，agent 运行时不需要）。

用法:
    python3 scripts/build_data.py world      # 联合国 M49 → data/world.tsv

为什么有这个脚本：名录必须能追溯到一份公开的官方文件，而不是模型凭记忆写的。
重建后 data/README.md 的版本表要记一行。
"""
from __future__ import annotations

import html
import re
import ssl
import sys
import urllib.request
from datetime import date
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
UA = "travel-planner-skill/0.2 (data build)"
M49_URL = "https://unstats.un.org/unsd/methodology/m49/overview/"


def _ctx() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60, context=_ctx()) as r:
        return r.read().decode("utf-8", "replace")


def table_rows(page: str, table_id: str) -> list[list[str]]:
    m = re.search(r'<table id\s*=\s*"%s".*?</table>' % table_id, page, re.S)
    if not m:
        raise SystemExit(f"M49 页面里找不到表 {table_id}，页面结构可能变了")
    body = re.sub(r"<!--.*?-->", "", m.group(0), flags=re.S)
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]
        if cells:
            out.append(cells)
    return out


def continent_of(region_en: str, sub_en: str, inter_en: str) -> str:
    if region_en == "Americas":
        return "South America" if inter_en == "South America" else "North America"
    return region_en  # Africa / Asia / Europe / Oceania


def build_world() -> int:
    page = fetch(M49_URL)
    en = table_rows(page, "downloadTableEN")
    zh = table_rows(page, "downloadTableZH")
    # 列：Global code, Global name, Region code, Region name, Sub-region code, Sub-region name,
    #     Intermediate code, Intermediate name, Country or Area, M49, ISO2, ISO3, ...
    head = en[0]
    if "M49 Code" not in " ".join(head):
        raise SystemExit(f"M49 英文表表头不认识：{head[:12]}")
    zh_by_code = {r[9]: r[8] for r in zh[1:] if len(r) > 9}
    rows = []
    for r in en[1:]:
        if len(r) < 12 or not r[3]:
            continue  # 南极洲等没有大区的
        cont = continent_of(r[3], r[5], r[7])
        name_en, code, iso2, iso3 = r[8], r[9], r[10], r[11]
        name_zh = zh_by_code.get(code, "")
        if not name_zh:
            continue
        aliases = ";".join(x for x in (iso2, iso3) if x)
        rows.append((cont, name_zh, name_en, aliases, code))
    rows.sort(key=lambda x: (x[0], x[4]))
    today = date.today().isoformat()
    lines = [
        f"<!-- 国家与地区名录（UN M49）。生成：scripts/build_data.py world，{today} 读取。",
        f"     来源：联合国统计司 Standard country or area codes (M49)｜{M49_URL}｜{today} 读取",
        "     列：大洲·中文名·英文名·别名（ISO2;ISO3）·M49 代码",
        "     大洲按 M49 大区划分；美洲拆成 North America（含中美、加勒比）与 South America。",
        "     这是候选词表，不含任何判断。签证/气候/航线一律按 references/sources.md 查官方。 -->",
    ]
    lines += ["\t".join(r) for r in rows]
    (DATA_DIR / "world.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    by = {}
    for r in rows:
        by[r[0]] = by.get(r[0], 0) + 1
    print(f"写入 data/world.tsv：{len(rows)} 个国家/地区  " + "  ".join(f"{k} {v}" for k, v in sorted(by.items())))
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    if sys.argv[1] == "world":
        return build_world()
    print(f"未知子命令：{sys.argv[1]}\n")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
