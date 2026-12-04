#!/usr/bin/env python3
"""共用事实库：按本趟的需求查能用的事实（v0.7）。

事实跨行程共用（trips/_facts/事实.jsonl），判断不共用（各趟文件夹里）。
一条事实能不能用在这一趟，要同时满足：
    1. 对象和项对得上
    2. 适用条件覆盖本趟：季节/开放看月份，航班看航季，节假日看年份，签证看护照类型
    3. 没过期：出行提醒、签证 7 天；开放/门票 30 天；航班 180 天（且航季相同）；季节 1 年；节假日 400 天

本趟的条件从本趟文件夹的 需求单.md 读（window、from、passport）。

用法:
    python3 scripts/facts.py find <本趟文件夹> --object 埃及 [--item 签证]
    python3 scripts/facts.py need <本趟文件夹> --for deep            # 候选 × 五类：哪些已有、哪些要抓
    python3 scripts/facts.py need <本趟文件夹> --for verify          # 勾选的点 × 开放/预约
    python3 scripts/facts.py need <本趟文件夹> --for "埃及:签证,季节;约旦:航班"
    python3 scripts/facts.py import <旧事实库.jsonl> …              # 只导入有效期内、适用条件推得出的

need 把清单写进本趟文件夹的 事实清单.md，派子 agent 时原样贴进指令。

退出码: 0 = 正常; 1 = 有缺; 2 = 用法错误; 3 = find 没找到。
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch as F  # noqa: E402
import routes as R  # noqa: E402
from md import parse_front_matter  # noqa: E402

DEEP_ITEMS = ["出行提醒", "签证", "季节", "航班", "人流"]
DEEP_ITEMS_CN = ["开放", "季节", "交通", "人流"]          # 国内：没有签证、出行提醒；可达看高铁/航班，开放看索道检修、闭园


def domestic(scope) -> bool:
    names = {"国内", "中国"}
    tsv = Path(__file__).resolve().parent.parent / "data" / "china.tsv"
    if tsv.is_file():
        for ln in tsv.read_text(encoding="utf-8").splitlines():
            if "\t" in ln:
                for c in ln.split("\t")[:2] + ln.split("\t")[3:4]:      # 省、地名、别名
                    for x in re.split(r"[、,，/;；]", c):
                        if x.strip():
                            names |= {x.strip(), re.sub(r"(省|市|自治区|壮族自治区|回族自治区|维吾尔自治区|特别行政区)$", "", x.strip())}
    sc = scope if isinstance(scope, list) else [scope]
    return bool(sc) and all(str(s).strip() in names for s in sc if str(s).strip())
VERIFY_ITEMS = ["开放"]
FLAG = {"month": "--month", "year": "--year", "season": "--season", "passport": "--passport"}


# ---------------------------------------------------------------- 本趟条件

def trip_ctx(trip: Path) -> dict:
    b = trip / "需求单.md"
    if not b.is_file():
        raise FileNotFoundError(f"{trip} 里没有 需求单.md")
    fm, _, err = parse_front_matter(b.read_text(encoding="utf-8"))
    if err:
        raise ValueError(f"需求单.md：{err}")
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})", str(fm.get("window", "")))
    if not m:
        raise ValueError("需求单.md 的 window 要写成 YYYY-MM-DD..YYYY-MM-DD")
    a, z = (datetime.strptime(x, "%Y-%m-%d").date() for x in m.groups())
    days = [a + timedelta(days=i) for i in range((z - a).days + 1)]
    return {"months": sorted({d.month for d in days}), "years": sorted({d.year for d in days}),
            "seasons": sorted({R.season_of(d)[0] for d in days}), "from": fm.get("from", ""),
            "passport": fm.get("passport") or "中国普通护照", "window": fm["window"]}


def usable(rec: dict, ctx: dict) -> tuple[bool, str]:
    cname, _, ttl, req = F.cat_of(rec)
    if rec.get("kind") == "estimate":
        return False, "估算不是事实"
    age = F.age_days(rec)
    if age > ttl:
        return False, f"过期（{cname}，{age} 天 > {ttl} 天）"
    a = rec.get("applies") or {}
    for k in req:
        if k not in a:
            return False, f"没写适用条件 {k}"
    if "month" in a and not set(a["month"]) & set(ctx["months"]):
        return False, f"月份不对（适用 {a['month']} 月，本趟 {ctx['months']} 月）"
    if "year" in a and a["year"] not in ctx["years"]:
        return False, f"年份不对（{a['year']}）"
    if "season" in a and a["season"] not in ctx["seasons"]:
        return False, f"航季不对（{a['season']}）"
    if "passport" in a and a["passport"] != ctx["passport"]:
        return False, f"护照类型不对（{a['passport']}）"
    return True, ""


def same_object(a: str, b: str) -> bool:
    a, b = re.sub(r"[（(].*", "", a).strip(), re.sub(r"[（(].*", "", b).strip()
    return bool(a and b) and (a in b or b in a)


def cat_name(item: str) -> str:
    return F.cat_of({"item": item})[0]


def mentions(r: dict, name: str) -> bool:
    n = re.sub(r"[（(].*", "", name).strip()
    return bool(n) and (n in r.get("claim", "") or n in r.get("quote", ""))


def lookup(lib: list[dict], ctx: dict, obj: str, item: str | None,
           parent: str = "") -> tuple[list[dict], list[tuple[dict, str]]]:
    """parent：上级地名（攻略的 scope，比如三清山）。子 agent 常把景点的事实记在上级名下，
    原话里提到这个景点的也算。"""
    ok, bad = [], []
    for r in lib:
        o = r.get("object", "")
        if not (same_object(o, obj) or (parent and same_object(o, parent) and mentions(r, obj))):
            continue
        if item and cat_name(r.get("item", "")) != cat_name(item):
            continue
        good, why = usable(r, ctx)
        (ok.append(r) if good else bad.append((r, why)))
    return ok, bad


def flags_for(item: str, ctx: dict) -> str:
    _, _, _, req = F.cat_of({"item": item})
    val = {"month": ",".join(map(str, ctx["months"])), "year": str(ctx["years"][0]),
           "season": ctx["seasons"][0], "passport": ctx["passport"]}
    return " ".join(f"{FLAG[k]} {val[k]}" for k in req)


# ---------------------------------------------------------------- 命令

def cmd_find(argv: list[str]) -> int:
    o, rest = F.opts(argv, ("--object", "--item"))
    if not rest or "--object" not in o:
        print("用法：facts.py find <本趟文件夹> --object 埃及 [--item 签证]")
        return 2
    trip = Path(rest[0])
    ctx = trip_ctx(trip)
    ok, bad = lookup(F.read_lib(F.shared("facts", trip)), ctx, o["--object"], o.get("--item"))
    for r in ok:
        print(f"✅ {r['id']}  {r['object']}·{r['item']}：{r['claim']}｜{r['fetched_at'][:10]}")
    for r, why in bad[:10]:
        print(f"   {r['id']} 不能用：{why}")
    if not ok:
        print(f"共用库里没有本趟能用的「{o['--object']}{'·' + o['--item'] if o.get('--item') else ''}」")
        return 3
    return 0


def targets(trip: Path, which: str) -> list[tuple[str, list[str]]]:
    if which == "deep":
        cand = trip / "候选.md"
        fm, _, _ = parse_front_matter(cand.read_text(encoding="utf-8")) if cand.is_file() else ({}, 0, None)
        names = (fm or {}).get("picked") or (fm or {}).get("candidates") or []
        names = [x for x in ([names] if isinstance(names, str) else names) if x]
        if not names:
            raise ValueError("候选.md 的 front matter 里还没有 picked（确认点选进来的候选）")
        items = DEEP_ITEMS_CN if domestic((fm or {}).get("scope") or []) else DEEP_ITEMS
        return [(n, items) for n in names]
    if which == "verify":
        text = (trip / "需求单.md").read_text(encoding="utf-8")
        pts = []
        for ln in text.splitlines():
            m = re.match(r"^\|\s*N\d+\s*\|\s*必去（片区勾选[^|]*\|([^|]+)\|", ln)
            if m:
                pts += [x.strip() for x in re.split(r"[、,，]", m.group(1)) if x.strip()]
        if not pts:
            raise ValueError("需求单里还没有「必去（片区勾选）」条目：先 flow.py record pick")
        return [(p, VERIFY_ITEMS) for p in pts]
    out = []
    for part in which.split(";"):
        if ":" in part:
            obj, items = part.split(":", 1)
            out.append((obj.strip(), [x.strip() for x in items.split(",") if x.strip()]))
    if not out:
        raise ValueError("--for 写 deep / verify，或 \"埃及:签证,季节;约旦:航班\"")
    return out


def cmd_need(argv: list[str]) -> int:
    o, rest = F.opts(argv, ("--for",))
    if not rest or "--for" not in o:
        print("用法：facts.py need <本趟文件夹> --for deep|verify|\"对象:项,项;…\"")
        return 2
    trip = Path(rest[0]).resolve()
    try:
        ctx = trip_ctx(trip)
        tg = targets(trip, o["--for"])
    except (FileNotFoundError, ValueError) as e:
        print(f"❌ {e}")
        return 2
    lib = F.read_lib(F.shared("facts", trip))
    summ, rname = {}, ""
    for s_ in ctx["seasons"]:                  # 直飞清单里有的国家，航班这一项算已有
        rp = F.ws_root(trip) / "trips" / f"直飞-{s_}.tsv"
        if rp.is_file():
            rows, _, probs = R.read_routes(rp)
            if not probs:
                summ, rname = R.summarize(rows), rp.name
                break
    parent = ""
    if o["--for"] == "verify":
        sp = trip / "state.json"
        sc = json.loads(sp.read_text(encoding="utf-8")).get("scope", "") if sp.is_file() else ""
        parent = sc if isinstance(sc, str) else ""
    have, lack = [], []
    for obj, items in tg:
        for it in items:
            ok, _ = lookup(lib, ctx, obj, it, parent)
            if not ok and cat_name(it) == "航班":
                key = next((k for k in summ if same_object(k, obj)), None)
                if key:
                    hubs = "、".join(sorted(summ[key]["hubs"]))
                    ok = [{"id": f"直飞清单 {rname}（{hubs}，最短 {summ[key]['min'] or '?'} 小时）"}]
            (have if ok else lack).append((obj, it, ok))
    lines = [f"# 事实清单（{o['--for']}）",
             f"本趟：{ctx['window']}，{ctx['months']} 月，航季 {'/'.join(ctx['seasons'])}，{ctx['passport']}",
             f"共用库：{F.shared('facts', trip)}", "",
             f"## 已有，直接引用（{len(have)}）"]
    lines += [f"- {obj}·{it}：" + "、".join(r["id"] for r in ok) for obj, it, ok in have] or ["- 无"]
    lines += ["", f"## 要抓（{len(lack)}）——每条用下面的适用条件记", ""]
    for obj, it, _ in lack:
        lines.append(f"- {obj}·{it}：fetch.py fact <官方url> --object {re.sub(r'[（(].*', '', obj)} --item {it} "
                     f"{flags_for(it, ctx)} --claim \"…\" --quote \"…\"".replace("  ", " "))
    out = "\n".join(lines) + "\n"
    (trip / "事实清单.md").write_text(out, encoding="utf-8")
    print(out)
    print(f"（已写入 {trip / '事实清单.md'}）")
    return 1 if lack else 0


EN_MONTH = {m: i for m, i in F.MONTHS.items()}


def infer(rec: dict) -> dict | None:
    """旧库没有 applies：从结论/原文推适用条件；推不出必填项就返回 None。"""
    cname, _, _, req = F.cat_of(rec)
    a = dict(rec.get("applies") or {})
    text = f"{rec.get('claim', '')} {rec.get('quote', '')}"
    if "month" in req and "month" not in a:
        ms = {int(x) for x in re.findall(r"(?<!\d)(1[0-2]|[1-9])\s*月", rec.get("claim", ""))}
        if not ms:                         # 结论没写月份才看英文月份；超过 2 个月的不当成某月的事实
            ms = {EN_MONTH[w.lower()] for w in re.findall(r"[A-Za-z]+", text) if w.lower() in EN_MONTH and len(w) > 3}
            if len(ms) > 2:
                return None
        if not ms:
            return None
        a["month"] = sorted(ms)
    if "year" in req and "year" not in a:
        ys = re.findall(r"(20\d\d)", rec.get("claim", ""))
        if not ys:
            return None
        a["year"] = int(ys[0])
    if "season" in req and "season" not in a:
        try:
            a["season"] = R.season_of(datetime.fromisoformat(rec["fetched_at"]).date())[0]
        except (KeyError, ValueError):
            return None
    if "passport" in req and "passport" not in a:
        a["passport"] = "中国普通护照"
    return a


def cmd_import(argv: list[str]) -> int:
    if not argv:
        print("用法：facts.py import <旧事实库.jsonl> …")
        return 2
    dst = F.shared("facts")
    have = {(r.get("url"), F.squash(r.get("quote", "")), str(r.get("applies"))) for r in F.read_lib(dst)}
    n_ok = n_old = n_noinfer = n_dup = 0
    for src in argv:
        p = Path(src)
        for r in F.read_lib(p):
            if r.get("kind") == "estimate" or not r.get("quote"):
                continue
            cname, _, ttl, _ = F.cat_of(r)
            if F.age_days(r) > ttl:
                n_old += 1
                continue
            a = infer(r)
            if a is None:
                n_noinfer += 1
                continue
            key = (r.get("url"), F.squash(r.get("quote", "")), str(a))
            if key in have:
                n_dup += 1
                continue
            have.add(key)
            rec = {k: v for k, v in r.items() if k not in ("id", "reused_from")}
            rec.update({"id": "", "applies": a, "imported_from": {"lib": p.name, "id": r.get("id")}})
            F.append_locked(dst, rec, "F")
            n_ok += 1
    print(f"导入 {n_ok} 条 → {dst}\n跳过：过期 {n_old}、推不出适用条件 {n_noinfer}、重复 {n_dup}")
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    fn = {"find": cmd_find, "need": cmd_need, "import": cmd_import}.get(sys.argv[1])
    if not fn:
        print(__doc__)
        return 2
    try:
        return fn(sys.argv[2:])
    except (FileNotFoundError, ValueError) as e:
        print(f"❌ {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
