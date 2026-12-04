#!/usr/bin/env python3
"""硬条件过滤：需求单里写死的条件由脚本过，不由 agent 写（v0.7）。

为什么：「单程 ≤8 小时」这种条件，agent 手写 200 行「待定（长线）」既费 token，又容易措辞绕规则、
改了条件后数字没跟着变。脚本按需求单 + 直飞清单 + 共用事实库算，每条带差值。

需求单 front matter 里能写的硬条件（值后面括号写需求单编号）：
    hard_flight_h: 8 (N3)        单程飞行上限（小时），只对国家级条目（出国 / 大洲范围）
    出行提醒：共用事实库里本趟能用的「出行提醒」事实是全境「暂勿前往 / 避免前往 / 撤离」→ 砍（不用写进 front matter）；
              只点了部分省份、边境的不砍，列进「部分地区有提醒」给 agent 看

结果：
    砍（硬条件 N3：最短直飞 11.4 小时，超 3.4 小时）        超出 2 小时以上
    待定（差一点：最短直飞 9.5 小时，超 N3 的 8 小时 1.5 小时）  超出 2 小时以内 → 确认点单独列给用户
    （清单里没有、但共用库里有本航季的官方直飞事实：按事实里的时长算；没写时长就交给 agent）
    待定（航程未核实）                                     直飞清单覆盖不完整、清单里没有、库里也没有
    砍（硬条件 N3：直飞清单里没有直飞）                       清单覆盖完整、清单里没有
    砍（出行提醒：…）                                      依据 F-xxx
没写进结果的就是「过了硬条件」，交给 agent 判断。

用法:
    python3 scripts/filter.py <本趟文件夹>
输出：本趟文件夹/filter.json（flow.py 读）+ 过滤结果.md（给人看）。
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch as F  # noqa: E402
import facts as FA  # noqa: E402
import routes as R  # noqa: E402
from md import load_pool, parse_front_matter  # noqa: E402

NEAR_H = 2.0
ADVISORY_RE = re.compile(r"暂勿前往|避免前往|立即撤离|尽快撤离")


def whole_country(r: dict) -> bool:
    """只有全境的提醒才砍；只点了省、府、边境的不砍（泰国南部三府不等于泰国）。"""
    c = r.get("claim", "")
    obj = re.sub(r"[（(].*", "", r.get("object", "")).strip()
    return bool((re.search(r"全境|全国", c) and re.search(r"暂勿前往|避免前往|撤离", c) and not re.search(r"其余|以外", c))
                or (obj and re.search(rf"(暂勿前往|避免前往){re.escape(obj)}", c)))


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.is_file() else ""


def hard_of(fm: dict) -> dict:
    out = {}
    m = re.match(r"\s*([\d.]+)\s*[（(]\s*(N\d+)\s*[)）]", str(fm.get("hard_flight_h", "")))
    if m:
        out["flight"] = (float(m.group(1)), m.group(2))
    return out


def hard_sig(trip: Path) -> str:
    fm, _, _ = parse_front_matter((trip / "需求单.md").read_text(encoding="utf-8"))
    return json.dumps(hard_of(fm or {}), ensure_ascii=False, sort_keys=True)


def routes_file(trip: Path, ctx: dict) -> Path | None:
    ws = F.ws_root(trip)
    for s in ctx["seasons"]:
        p = ws / "trips" / f"直飞-{s}.tsv"
        if p.is_file():
            return p
    return None


def flight_fact(lib: list[dict], ctx: dict, keys: list[str]):
    """共用库里本趟能用的直飞事实 → (事实, 小时或 None)。"""
    for r in lib:
        if F.cat_of(r)[0] != "航班" or not FA.usable(r, ctx)[0] or "直飞" not in r.get("claim", ""):
            continue
        if any(FA.same_object(r.get("object", ""), k) for k in keys):
            m = re.search(r"([\d.]+)\s*(?:个)?小时", r.get("claim", ""))
            return r, (float(m.group(1)) if m else None)
    return None


def run(trip: Path) -> dict:
    trip = trip.resolve()
    brief = trip / "需求单.md"
    fm, _, err = parse_front_matter(brief.read_text(encoding="utf-8"))
    if err:
        raise ValueError(f"需求单.md：{err}")
    hard = hard_of(fm)
    ctx = FA.trip_ctx(trip)
    pool = trip / "海选池.md"
    entries, probs = load_pool(pool)
    if probs:
        raise ValueError("；".join(probs))
    lib = F.read_lib(F.shared("facts", trip))
    rows, near, notes = [], [], []
    via = {}                                 # 过了硬条件、靠共用库直飞事实过的：海选表依据要引它

    # 出行提醒（共用库里本趟能用的）
    adv, partial = {}, {}
    for r in lib:
        if F.cat_of(r)[0] == "出行提醒" and ADVISORY_RE.search(r.get("claim", "")) and FA.usable(r, ctx)[0]:
            k = re.sub(r"[（(].*", "", r["object"]).strip()
            if whole_country(r):
                adv.setdefault(k, r)
            else:
                partial.setdefault(k, []).append(r["id"])

    # 直飞
    summ, full, rfile = {}, False, None
    if "flight" in hard:
        rfile = routes_file(trip, ctx)
        if not rfile:
            raise ValueError(f"需求单写了 hard_flight_h，但工作区 trips/ 里没有本航季（{'/'.join(ctx['seasons'])}）的直飞清单："
                             f"先跑 routes.py build --out trips/直飞-{ctx['seasons'][0]}.tsv")
        rrows, head, rprobs = R.read_routes(rfile)
        if rprobs:
            raise ValueError("；".join(rprobs))
        summ = R.summarize(rrows)
        full, _ = R.coverage(head)
        notes.append(f"直飞清单：{rfile.name}（{R.season_line(head)}，覆盖{'完整' if full else '不完整'}）")
    countries = {n for n, _ in R.country_names()} if "flight" in hard else set()

    for e in entries:
        name = e["keys"][0]
        hit = next((adv[k] for k in e["keys"] if k in adv), None)
        if hit:
            rows.append({"name": name, "result": f"砍（出行提醒：{hit['claim'][:30]}）", "evidence": hit["id"]})
            continue
        if "flight" not in hard:
            continue
        lim, nid = hard["flight"]
        key = next((k for k in e["keys"] if k in summ), None)
        is_country = key or any(k in countries for k in e["keys"])
        if not is_country:
            continue
        if key and summ[key]["min"]:
            h = float(summ[key]["min"])
            if h <= lim:
                continue
            d = round(h - lim, 1)
            if d <= NEAR_H:
                rows.append({"name": name, "result": f"待定（差一点：最短直飞 {h:g} 小时，超 {nid} 的 {lim:g} 小时 {d:g} 小时）",
                             "evidence": rfile.name})
                near.append({"name": name, "hours": h, "over": d})
            else:
                rows.append({"name": name, "result": f"砍（硬条件 {nid}：最短直飞 {h:g} 小时，超 {d:g} 小时）",
                             "evidence": rfile.name})
        elif (ff := flight_fact(lib, ctx, e["keys"])):
            fr, h = ff                       # 清单没有，但共用库里有本航季的官方直飞事实
            if h is None or h <= lim:
                via[name] = fr["id"]
                continue
            d = round(h - lim, 1)
            if d <= NEAR_H:
                rows.append({"name": name, "result": f"待定（差一点：直飞约 {h:g} 小时，超 {nid} 的 {lim:g} 小时 {d:g} 小时）",
                             "evidence": fr["id"]})
                near.append({"name": name, "hours": h, "over": d})
            else:
                rows.append({"name": name, "result": f"砍（硬条件 {nid}：直飞约 {h:g} 小时，超 {d:g} 小时）", "evidence": fr["id"]})
        elif full:
            rows.append({"name": name, "result": f"砍（硬条件 {nid}：直飞清单里没有直飞）", "evidence": rfile.name})
        else:
            rows.append({"name": name, "result": "待定（航程未核实）", "evidence": "—"})

    if partial:
        notes.append("部分地区有提醒（不砍，agent 判断时看）：" + "；".join(f"{k}（{'、'.join(v)}）" for k, v in partial.items()))
    out = {"generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
           "pool_sha": sha(pool), "hard": hard_sig(trip), "rows": rows, "near": near, "notes": notes,
           "passed": [e["keys"][0] for e in entries if e["keys"][0] not in {r["name"] for r in rows}], "via": via}
    (trip / "filter.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    md = ["# 硬条件过滤结果（filter.py 生成，不要手改）", "",
          f"生成：{out['generated_at']}｜池子 {len(entries)} 条｜过了硬条件 {len(out['passed'])} 条", *notes, "",
          f"## 差一点就进（{len(near)}）——确认点单独问", ""]
    md += [f"- {n['name']}：最短直飞 {n['hours']:g} 小时，超 {n['over']:g} 小时" for n in near] or ["- 无"]
    md += ["", "## 过滤掉的", "", "| 地方 | 结果 | 依据 |", "|---|---|---|"]
    md += [f"| {r['name']} | {r['result']} | {r['evidence']} |" for r in rows]
    md += ["", f"## 过了硬条件（{len(out['passed'])}）——agent 在候选.md 的海选表里逐个判断", "",
           "、".join(n + (f"（直飞依据 {via[n]}）" if n in via else "") for n in out["passed"])]
    (trip / "过滤结果.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return out


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    trip = Path(sys.argv[1])
    try:
        out = run(trip)
    except (FileNotFoundError, ValueError) as e:
        print(f"❌ {e}")
        return 1
    cut = sum(r["result"].startswith("砍") for r in out["rows"])
    print(f"✅ 过滤完成：砍 {cut}、待定 {len(out['rows']) - cut}（其中差一点 {len(out['near'])}）、过了硬条件 {len(out['passed'])}")
    for n in out["notes"]:
        print("   " + n)
    if out["near"]:
        print("   差一点就进：" + "、".join(f"{n['name']}（超 {n['over']:g}h）" for n in out["near"]))
    print(f"   详情：{trip.resolve() / '过滤结果.md'}")
    print("下一步：在 候选.md 的海选表里只判断「过了硬条件」的那些（过滤掉的不用写）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
