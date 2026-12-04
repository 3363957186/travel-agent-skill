#!/usr/bin/env python3
"""把产出渲染成飞书版：候选文档（模式一）出「决策版」，玩法清单 / 行程方案去掉文件头和 ID 后全文照搬。

为什么用脚本：模型手剪容易漏章节、改数字；文件头直接贴进飞书会被渲染成标题。

飞书决策版包含：
    标题、查询时间 → 结论（含预算档位表）→ 主题 → 候选正文 → 推荐 → 否决 → 微调需求单 → 待确认
    → 确认记录 → 附：海选摘要（按理由归类，一类一行；完整海选表、筛选、事实 ID 留在本地文件）
正文里的事实 ID（F-012）、估算 ID（E-003）去掉，来源行保留。

用法:
    python3 scripts/render_feishu.py <候选.md> --out <决策版.md>
    lark-cli … docs +update --command overwrite --content @<决策版.md> --doc-format markdown

退出码: 0 = 正常; 2 = 用法错误。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import md as CC  # noqa: E402

KEEP = ["结论", "主题", "假设", "候选", "深挖复核", "推荐", "否决", "微调需求单", "待确认", "确认记录"]
ID_GROUP = r"[FEG]-\d{3,}(?:\s*[、,，/+＋和]\s*[FEG]-\d{3,})*"
CATS = [
    ("出行安全", r"提醒|风险|暂勿|安全|治安|政局|战"),
    ("季节天气", r"季|雨|风|浪|台风|冷|热|雪|水温|气温"),
    ("路程直飞", r"直飞|长线|路程|往返|航程"),
    ("主题与硬要求", r"主题|硬要求|水上|徒步|体力|同类|代表|撑不满|内容|偏好|出国|城市型"),
]


def strip_ids(s: str) -> str:
    s = re.sub(r"\s*[（(]\s*" + ID_GROUP + r"\s*[)）]", "", s)
    s = re.sub(r"\s*[｜|]\s*(?:事实|估算|攻略)\s*" + ID_GROUP, "", s)
    s = re.sub(r"(?:事实|估算|攻略)\s*" + ID_GROUP, "", s)
    s = re.sub(r"\b" + ID_GROUP + r"\b", "", s)
    # 编号去掉后括号里留下的残渣：「（：门票」「130 元，）」「（，未标站点）」「（）」
    s = re.sub(r"([（(])[\s：:，,、；;]+", r"\1", s)
    s = re.sub(r"[\s：:，,、；;]+([)）])", r"\1", s)
    s = re.sub(r"\s*[（(]\s*[)）]", "", s)
    s = re.sub(r"(?<=\S) {2,}(?=\S)", " ", s)
    return re.sub(r"[ \t]+$", "", s, flags=re.M)


def classify(reason: str) -> str:
    for name, rx in CATS:
        if re.search(rx, reason):
            return name
    return "其他"


def pool_summary(secs) -> list[str]:
    _, hb = CC.get(secs, "海选")
    if hb is None:
        return []
    kept, alt, pend, merged, cuts = [], [], [], [], {}
    for ln in hb:
        s = ln.strip()
        if s.startswith("|") and not re.match(r"^\|[\s:|-]+\|$", s) and "候选" not in s.split("|")[1]:
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 4:
                continue
            name, res = cells[0], cells[3].replace("**", "")
            if res.startswith("留下"):
                kept.append(name)
            elif res.startswith("备选"):
                alt.append(name)
            elif res.startswith("并入"):
                merged.append(name)
            elif res.startswith("待定"):
                pend.append(name)
            elif res.startswith("砍"):
                cuts.setdefault(classify(res), []).append(name)
            continue
        m = re.match(r"^\s*[-*]?\s*\**批量砍\**\s*[：:](.+)$", ln)
        if m:
            parts = [x.strip() for x in m.group(1).split("｜")]
            names = CC.split_names(parts[0])
            reason = next((x.split("：", 1)[-1] for x in parts[1:] if x.startswith("理由")), "")
            cuts.setdefault(classify(reason), []).extend(names)
    total = len(kept) + len(alt) + len(pend) + len(merged) + sum(len(v) for v in cuts.values())
    short = lambda xs: "、".join(x.split(" ")[0] for x in xs[:10]) + (f" 等 {len(xs)} 个" if len(xs) > 10 else "")
    out = [f"海选共过了 {total} 个地方：留下 {len(kept)}、并入 {len(merged)}、备选 {len(alt)}、待定 {len(pend)}、"
           f"砍掉 {sum(len(v) for v in cuts.values())}。", ""]
    if merged:
        out.append(f"- 并入候选方案（一日游 / 片区）：{short(merged)}")
    if pend:
        out.append(f"- 待定（长线 / 直飞未核实 / 查不到）：{short(pend)}")
    if alt:
        out.append(f"- 备选：{short(alt)}")
    for name, _ in CATS + [("其他", "")]:
        if cuts.get(name):
            out.append(f"- 因{name}砍掉 {len(cuts[name])} 个：{short(cuts[name])}")
    return out


def render(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    fm, off, _ = CC.parse_front_matter(text)
    body = text.splitlines()[off:]
    title = next((l for l in body if l.startswith("# ")), f"# {path.stem}")
    note = next((l for l in body if l.startswith("> ")), "")
    secs = CC.sections_of(body)
    out = [title, ""] + ([note, ""] if note else [])
    if CC.get(secs, "海选")[0] is None:       # 不是候选文档（玩法清单、行程方案）：全文照搬，只去文件头和 ID
        for name, sec in secs:
            out += [f"## {name}", ""] + [strip_ids(l) for l in sec]
            while out and not out[-1].strip():
                out.pop()
            out.append("")
        return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"
    for key in KEEP:
        name, sec = CC.get(secs, key)
        if sec is None:
            continue
        out += [f"## {name}", ""] + [strip_ids(l) for l in sec]
        while out and not out[-1].strip():
            out.pop()
        out.append("")
    summary = pool_summary(secs)
    fj = path.parent / "filter.json"            # v0.7：硬条件过滤掉的，按结果归类一行一类
    if fj.is_file():
        import json
        from collections import Counter
        fdat = json.loads(fj.read_text(encoding="utf-8"))
        kinds = Counter(re.sub(r"[：:（(].*", "", r["result"]) + ("（差一点）" if "差一点" in r["result"] else
                        "（航程未核实）" if "未核实" in r["result"] else "（硬条件）" if "硬条件" in r["result"] else
                        "（出行提醒）" if "出行提醒" in r["result"] else "") for r in fdat.get("rows", []))
        summary = [f"- 硬条件过滤 · {k}：{v} 个" for k, v in kinds.most_common()] + (summary or [])
    if summary:
        out += ["## 附：海选摘要", "",
                f"> 完整海选表、筛选过程和每条事实的出处在本地文件 `{path.name}`。", ""] + summary + [""]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


def main() -> int:
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    o = {}
    if "--out" in argv:
        i = argv.index("--out")
        o["out"] = argv[i + 1] if i + 1 < len(argv) else ""
        del argv[i:i + 2]
    src = Path(argv[0])
    if not src.is_file():
        print(f"找不到 {src}")
        return 2
    md = render(src)
    if o.get("out"):
        Path(o["out"]).write_text(md, encoding="utf-8")
        print(f"✅ 飞书决策版：{o['out']}（{len(md.splitlines())} 行，原文 {len(src.read_text(encoding='utf-8').splitlines())} 行）")
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
