#!/usr/bin/env python3
"""高德 POI 检索：给"发现"阶段补长尾（书里没写、地图上有的东西）。

用法:
    export AMAP_KEY=你的高德Web服务key
    python3 poi_search.py text  "温泉" --city 保山 --limit 15
    python3 poi_search.py near  "103.49,25.02" --radius 3000 --keywords 古建
    python3 poi_search.py text  "博物馆" --city 腾冲 --dry-run

key 也可以放在 ~/.config/travel-agent/amap.key。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BASE_TEXT = "https://restapi.amap.com/v3/place/text"
BASE_NEAR = "https://restapi.amap.com/v3/place/around"


def load_key() -> str:
    key = os.environ.get("AMAP_KEY", "").strip()
    if key:
        return key
    p = Path.home() / ".config/travel-agent/amap.key"
    if p.is_file():
        return p.read_text(encoding="utf-8").strip()
    return ""


def build(mode: str, args: dict) -> tuple[str, dict]:
    if mode == "text":
        url = BASE_TEXT
        params = {
            "key": args["key"],
            "keywords": args["target"],
            "offset": str(args["limit"]),
            "page": "1",
            "extensions": "all",
        }
        if args.get("city"):
            params["city"] = args["city"]
            params["citylimit"] = "true"
    elif mode == "near":
        url = BASE_NEAR
        params = {
            "key": args["key"],
            "location": args["target"],
            "radius": str(args["radius"]),
            "offset": str(args["limit"]),
            "page": "1",
            "extensions": "all",
        }
        if args.get("keywords"):
            params["keywords"] = args["keywords"]
    else:
        raise ValueError(mode)
    return url, params


def fetch(url: str, params: dict) -> dict:
    q = urllib.parse.urlencode(params)
    with urllib.request.urlopen(f"{url}?{q}", timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def render(data: dict) -> str:
    pois = data.get("pois", [])
    if not pois:
        return "（无结果）"
    lines = []
    for p in pois:
        rating = (p.get("biz_ext") or {}).get("rating") or "-"
        lines.append(
            f"- {p.get('name','')} | {p.get('type','').split(';')[-1]} | "
            f"{p.get('address','') or '-'} | 评分 {rating} | {p.get('location','')}"
        )
    return "\n".join(lines)


def main() -> int:
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    mode = argv.pop(0)
    if mode not in ("text", "near") or not argv:
        print(__doc__)
        return 2
    target = argv.pop(0)

    opts = {"limit": 15, "radius": 3000, "city": "", "keywords": ""}
    dry = False
    while argv:
        a = argv.pop(0)
        if a == "--dry-run":
            dry = True
        elif a == "--city" and argv:
            opts["city"] = argv.pop(0)
        elif a == "--keywords" and argv:
            opts["keywords"] = argv.pop(0)
        elif a == "--radius" and argv:
            opts["radius"] = int(argv.pop(0))
        elif a == "--limit" and argv:
            opts["limit"] = min(25, int(argv.pop(0)))
        else:
            print(f"未知参数: {a}")
            return 2

    key = load_key()
    if not key and not dry:
        print("缺少高德 key。\n"
              "1) 去 https://console.amap.com 创建应用，添加「Web服务」类型的 key（免费）\n"
              "2) export AMAP_KEY=xxx，或写入 ~/.config/travel-agent/amap.key\n"
              "3) 再跑一次；没有 key 时用地图网页 + 搜索降级，不要编数据")
        return 2

    url, params = build(mode, {"key": key or "DRY_RUN_KEY", "target": target, **opts})
    if dry:
        q = urllib.parse.urlencode(params)
        print(f"GET {url}?{q}")
        return 0

    try:
        data = fetch(url, params)
    except Exception as e:  # 网络/超时
        print(f"请求失败: {e}")
        return 1

    if str(data.get("status")) != "1":
        print(f"高德返回错误: {data.get('info')} (infocode={data.get('infocode')})")
        return 1

    print(f"# {mode} · {target} · {len(data.get('pois', []))} 条")
    print(render(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
