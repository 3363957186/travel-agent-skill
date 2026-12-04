#!/usr/bin/env python3
"""排日：脚本按坐标把勾中的点分组，agent 只决定哪组放哪天、组内顺序（v0.7）。

为什么：模型排日最常见的错是来回折返、跨区跳跃。地理关系脚本算得准，模型只做取舍。

点从哪来：需求单里「必去（片区勾选·…）」条目（flow.py record 片区勾选 写的）。
坐标从哪来（缓存在本趟文件夹的 坐标.json，可以手改补）：
    国内：高德地理编码（要 AMAP_KEY 或 ~/.config/travel-agent/amap.key）
    海外：OpenStreetMap Nominatim（每秒 1 次）
    都查不到：坐标.json 里这个点是 null，补上 [纬度, 经度] 再跑；补不了就在行程里单独写。

用法:
    python3 scripts/days.py group <本趟文件夹> [--km 5]    # 分组：组内两两 ≤ km 公里（默认按需求单步行上限，最少 3）
    python3 scripts/days.py check <本趟文件夹>              # 查 行程.md：勾中的点都排进去了吗、有没有一天里跨组跳跃

退出码: 0 = 正常; 1 = 有 error; 2 = 用法错误。
"""
from __future__ import annotations

import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch as F  # noqa: E402

UA = "travel-planner-skill/0.7 (itinerary grouping)"
JUMP_KM = 25.0
DATA = Path(__file__).resolve().parents[1] / "data"


def picks(trip: Path) -> list[tuple[str, str]]:
    out = []
    for ln in (trip / "需求单.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\|\s*N\d+\s*\|\s*必去（片区勾选·([^）|]*)）\s*\|([^|]+)\|", ln)
        if m:
            out += [(m.group(1).strip(), x.strip()) for x in re.split(r"[、,，]", m.group(2)) if x.strip()]
    return out


def walk_km(trip: Path) -> float | None:
    for ln in (trip / "需求单.md").read_text(encoding="utf-8").splitlines():
        if re.match(r"^\|\s*N\d+\s*\|[^|]*(步行|走多少|节奏)", ln):
            m = re.search(r"(\d+(?:\.\d+)?)\s*(?:km|公里)", ln)
            if m:
                return float(m.group(1))
    return None


def domestic(scope: str) -> bool:
    t = (DATA / "china.tsv").read_text(encoding="utf-8")
    names = {c for ln in t.splitlines() if "\t" in ln for c in ln.split("\t")[:2]}
    return scope in names or any(scope.startswith(n.rstrip("省市")) for n in names if len(n) >= 2)


def geocode(name: str, scope: str, dom: bool) -> list[float] | None:
    q = f"{scope}{name}" if dom else f"{name}, {scope}"
    if dom:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from poi_search import load_key
        key = load_key()
        if not key:
            return None
        url = "https://restapi.amap.com/v3/geocode/geo?" + urllib.parse.urlencode({"key": key, "address": q})
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
                d = json.loads(r.read().decode("utf-8"))
            lon, lat = d["geocodes"][0]["location"].split(",")
            return [float(lat), float(lon)]
        except Exception:
            return None
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({"q": q, "format": "json", "limit": 1})
    try:
        time.sleep(1.1)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
            d = json.loads(r.read().decode("utf-8"))
        return [float(d[0]["lat"]), float(d[0]["lon"])] if d else None
    except Exception:
        return None


def km(a: list[float], b: list[float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def cluster(pts: dict[str, list[float]], lim: float) -> list[list[str]]:
    """完全连接聚类：组内任意两点 ≤ lim 公里。"""
    groups = [[n] for n in pts]
    while True:
        best = None
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                d = max(km(pts[a], pts[b]) for a in groups[i] for b in groups[j])
                if d <= lim and (best is None or d < best[0]):
                    best = (d, i, j)
        if not best:
            return sorted(groups, key=lambda g: (-len(g), g[0]))
        _, i, j = best
        groups[i] += groups.pop(j)


def center(g: list[str], pts: dict) -> list[float]:
    return [sum(pts[n][0] for n in g) / len(g), sum(pts[n][1] for n in g) / len(g)]


def cmd_group(argv: list[str]) -> int:
    o, rest = F.opts(argv, ("--km",))
    if not rest:
        print(__doc__)
        return 2
    trip = Path(rest[0]).resolve()
    st = json.loads((trip / "state.json").read_text(encoding="utf-8"))
    ps = picks(trip)
    if not ps:
        print("❌ 需求单里没有「必去（片区勾选·…）」：先做片区勾选")
        return 1
    cache_p = trip / "坐标.json"
    cache = json.loads(cache_p.read_text(encoding="utf-8")) if cache_p.is_file() else {}
    dom = domestic(st["scope"])
    for _, n in ps:
        if n not in cache or cache[n] is None:
            cache[n] = geocode(n, st["scope"], dom)
    cache_p.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    miss = [n for _, n in ps if not cache.get(n)]
    pts = {n: cache[n] for _, n in ps if cache.get(n)}
    lim = float(o.get("--km") or max(3.0, walk_km(trip) or 5.0))
    groups = cluster(pts, lim)
    out = {"km": lim, "groups": [{"id": f"G{i + 1}", "points": g, "center": center(g, pts)} for i, g in enumerate(groups)],
           "missing": miss}
    (trip / "分组.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"坐标来源：{'高德' if dom else 'OpenStreetMap'}｜组内两点 ≤ {lim:g} 公里｜{len(pts)} 个点 → {len(groups)} 组\n")
    for g in out["groups"]:
        near = sorted((km(g["center"], h["center"]), h["id"]) for h in out["groups"] if h is not g)[:2]
        print(f"{g['id']}：{'、'.join(g['points'])}" + (f"｜最近：{'、'.join(f'{i} {d:.0f}km' for d, i in near)}" if near else ""))
    if miss:
        print(f"\n⚠️ 没查到坐标：{'、'.join(miss)}——在 {cache_p} 里补 [纬度, 经度] 再跑，或在行程里单独安排")
    print("\n一组通常是一天（大组可拆两天、小组可两组并一天但要相邻）；你只排哪组哪天、组内顺序。")
    return 0


def cmd_check(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    trip = Path(argv[0]).resolve()
    gp = trip / "分组.json"
    plan = trip / "行程.md"
    if not gp.is_file() or not plan.is_file():
        print(f"❌ 缺 {'分组.json（先 days.py group）' if not gp.is_file() else '行程.md'}")
        return 1
    g = json.loads(gp.read_text(encoding="utf-8"))
    where = {p: x["id"] for x in g["groups"] for p in x["points"]}
    cen = {x["id"]: x["center"] for x in g["groups"]}
    text = plan.read_text(encoding="utf-8")
    days = re.split(r"^(?=##\s*(?:\d{1,2}-\d{1,2}|\d{4}-\d{2}-\d{2}))", text, flags=re.M)[1:]
    body = "\n".join(days)
    errs, warns = [], []
    for _, n in picks(trip):
        if n not in body:
            errs.append(f"勾中的「{n}」没排进任何一天（不去了要回到片区勾选改）")
    for d in days:
        title = d.splitlines()[0].strip("# ").strip()
        hit = sorted({where[p] for p in where if p in d})
        for i in range(len(hit)):
            for j in range(i + 1, len(hit)):
                dist = km(cen[hit[i]], cen[hit[j]])
                if dist > JUMP_KM:
                    errs.append(f"{title}：一天里跨组 {hit[i]}↔{hit[j]}（约 {dist:.0f} 公里）")
                elif dist > g["km"] * 2:
                    warns.append(f"{title}：{hit[i]} 和 {hit[j]} 放同一天，相距约 {dist:.0f} 公里")
    print(f"检查：{plan}\n结果：{len(errs)} error / {len(warns)} warn")
    for e in errs:
        print(f"  [ERROR] {e}")
    for w in warns:
        print(f"  [WARN ] {w}")
    return 1 if errs else 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    fn = {"group": cmd_group, "check": cmd_check}.get(sys.argv[1])
    return fn(sys.argv[2:]) if fn else (print(__doc__) or 2)


if __name__ == "__main__":
    sys.exit(main())
