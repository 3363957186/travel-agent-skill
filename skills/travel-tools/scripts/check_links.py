#!/usr/bin/env python3
"""把产出文件里的每个链接请求一遍，打不开的列出来（只报 warn，不判失败）。

用法:
    python3 scripts/check_links.py <候选.md 或 方案.md>

联网结果每次可能不同，所以这里只提醒。
实测抓到过的问题：四国汽船写成 shikikukisen.com（打不开），正确是 shikokukisen.com。

退出码: 0 = 全部能打开或只有 warn; 2 = 用法错误。
"""
from __future__ import annotations

import re
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

UA = "travel-planner-skill/0.2 (link check)"
URL_RE = re.compile(r"https?://[^\s｜|)）>\]]+")
SKIP = ("example.org", "example.com")


def _ctx() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def probe(url: str) -> str:
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=method, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=15, context=_ctx()) as r:
                return str(r.status)
        except urllib.error.HTTPError as e:
            if e.code in (403, 405, 429) and method == "HEAD":
                continue
            # 403/429 多半是站点挡脚本，不代表链接错；其余 4xx/5xx 记下来
            return str(e.code)
        except Exception as e:
            if method == "GET":
                return f"打不开（{type(e).__name__}）"
    return "?"


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    p = Path(sys.argv[1])
    if not p.is_file():
        print(f"找不到文件: {p}")
        return 2
    urls = []
    for u in URL_RE.findall(p.read_text(encoding="utf-8")):
        u = u.rstrip("。，,.;；")
        if u not in urls and not any(s in u for s in SKIP):
            urls.append(u)
    bad = []
    for u in urls:
        st = probe(u)
        ok = st.startswith(("2", "3")) or st in ("403", "429")
        print(f"  {'✅' if ok else '⚠️ '} {st:<16} {u}")
        if not ok:
            bad.append(u)
    print(f"\n共 {len(urls)} 个链接，{len(bad)} 个打不开。")
    if bad:
        print("打不开的要么改对，要么把那条事实降为「未核实」。403/429 是站点拒绝脚本访问，不算错。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
