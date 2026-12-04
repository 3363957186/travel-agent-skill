#!/usr/bin/env python3
"""交付前对账：成品里的事实是不是来自共用库（v0.9.1）。

查四件事，都是「用户在现场才会发现」的那类错：
    1. 引用的 F- / E- / G- 在不在共用库里
    2. 事实对这一趟能不能用（月份、航季、过期）
    3. 编号挂错：同一格 / 同一句里的数字，在它引的那几条的结论或原话里找不到
    4. 没编号的数字：带单位（小时、℃、元、公里、米、级、%）却不引任何编号的句子——多半是凭记忆写的
不查：停留多久（「**地点**（1.5 小时）」的括号、表格「时长」列）——那是判断，不是事实。
中文数字（一个半小时、二十分钟）按阿拉伯数字对。
带编号、数字也对得上，就说明它来自 fetch.py / lp.py 抓的页面。
不查格式、不查措辞、不拦流程：有问题就把输出原样给用户看，由用户决定。
引了档案（本人-R1）或需求单（N3）的句子算有出处，不列进第 4 类。

用法:
    python3 scripts/factcheck.py <本趟文件夹>                 # 查文件夹里的 候选.md / 玩法清单.md / 行程.md / 评审.md / 复盘.md
    python3 scripts/factcheck.py <本趟文件夹> <文件.md> …     # 只查指定的文件

退出码: 0 = 都对得上; 1 = 有对不上的; 2 = 用法错误。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch as F  # noqa: E402

PRODUCTS = ["候选.md", "玩法清单.md", "行程.md", "评审.md", "复盘.md"]
ID_RE = re.compile(r"\b([FEG])-(\d{3,})\b")
CODE_RE = re.compile(r"[A-Za-z]+-?\d+")                       # F-746、R1、N3、D1：编号里的数字不算
NUM_RE = re.compile(r"\d+(?:\.\d+)?")
UNIT_RE = re.compile(r"(?<![\d.≤≥<>])\d+(?:\.\d+)?\s*(?:[–\-~～至到]\s*\d+(?:\.\d+)?\s*)?"
                     r"(?:小时|h\b|分钟|min\b|℃|°C|°|度|元|km\b|公里|千米|米|m\b|级|%)")
SOURCED_RE = re.compile(r"-[RDUMO]\d+|\bN\d+\b")              # 引了档案或需求单
FW = str.maketrans("０１２３４５６７８９．", "0123456789.")


CN_DIG = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNIT = {"十": 10, "百": 100, "千": 1000, "万": 10000}
CN_RE = re.compile(r"([零〇一二两三四五六七八九十百千万点]+)(个)?(半)?(?=\s*(?:个)?(?:小时|钟头|分钟|公里|千米|米|元|度|级))")
HALF_RE = re.compile(r"(?<![零〇一二两三四五六七八九十百千万点\d])半(?=\s*(?:个)?(?:小时|钟头))")
STAY_RE = re.compile(r"(\*\*[^*]+\*\*)\s*[（(][^）)]*?(?:小时|分钟|\d\s*h)[^）)]*[）)]")


def cn_int(s: str) -> float:
    total = section = num = 0
    for ch in s:
        if ch in CN_DIG:
            num = CN_DIG[ch]
        elif ch == "万":
            total += (section + num) * 10000
            section = num = 0
        elif ch in CN_UNIT:
            section += (num or 1) * CN_UNIT[ch]
            num = 0
    return total + section + num


def cn_value(s: str) -> float:
    if "点" in s:
        a, b = s.split("点", 1)
        return cn_int(a) + float("0." + "".join(str(CN_DIG.get(c, 0)) for c in b) or 0)
    return cn_int(s)


def arabic(s: str) -> str:
    """中文数字改成阿拉伯数字：「一个半小时」→「1.5小时」「二十分钟」→「20分钟」「半小时」→「0.5小时」。
    官网原话常写中文，成品写阿拉伯数字（或反过来），意思一样就该对得上。"""
    def sub(m: re.Match) -> str:
        if not any(c in CN_DIG or c in CN_UNIT for c in m.group(1)):
            return m.group(0)
        v = cn_value(m.group(1)) + (0.5 if m.group(3) else 0)
        return f"{v:g}"
    return HALF_RE.sub("0.5", CN_RE.sub(sub, s))


def drop_stay(line: str, cols: set[int]) -> str:
    """停留多久是判断，不是事实（2026-12-03 定）：去掉「**地点**（1.5 小时）」的括号和表格「时长」列。"""
    line = STAY_RE.sub(r"\1", line)
    if cols and line.lstrip().startswith("|"):
        cells = line.strip().strip("|").split("|")
        line = "|" + "|".join("" if i in cols else c for i, c in enumerate(cells)) + "|"
    return line


def segments(line: str) -> list[str]:
    """表格按格切，正文按句切。"""
    parts = line.strip().strip("|").split("|") if line.lstrip().startswith("|") else [line]
    return [s for p in parts for s in re.split(r"[。；;]", p) if s.strip()]


def norm(n: str) -> str:
    n = n.rstrip("0").rstrip(".") if "." in n else n
    return n.lstrip("0") or "0"


def nums(s: str) -> set[str]:
    """所有数字（库里那条的结论和原话用）。"""
    s = CODE_RE.sub(" ", arabic(s.translate(FW).replace(",", "")))
    return {norm(n) for n in NUM_RE.findall(s)}


def unit_nums(s: str) -> list[str]:
    """只取带单位的数字（成品里的句子用）：「12 月」「2019 年」「12306」不算。"""
    s = CODE_RE.sub(" ", arabic(s.translate(FW).replace(",", "")))
    return [norm(n) for m in UNIT_RE.finditer(s) for n in NUM_RE.findall(m.group(0))]


def derived(n: str, seg: str, have: set[str]) -> bool:
    """「115 + 40 + 100 = 255」这种：等于同一句里两三个对得上的数之和，算对得上。"""
    from itertools import combinations
    try:
        vals = [float(x) for x in nums(seg) if x in have]
        target = float(n)
    except ValueError:
        return False
    return any(abs(sum(c) - target) < 1e-6 for k in (2, 3) for c in combinations(vals, k))


def rec_text(rec: dict) -> str:
    return " ".join(str(v) for k, v in rec.items() if isinstance(v, str) and k not in ("url", "final_url", "sha256", "fetched_at", "id")).translate(FW).replace(",", "")


def body_lines(text: str):
    """跳过 front matter 和代码块。"""
    lines, i, fence = text.splitlines(), 0, False
    if lines and lines[0].strip() == "---":
        i = next((k + 1 for k in range(1, len(lines)) if lines[k].strip() == "---"), 0)
    for no in range(i, len(lines)):
        if lines[no].lstrip().startswith("```"):
            fence = not fence
            continue
        if not fence:
            yield no + 1, lines[no]
LIB = {"F": ("facts", "事实库"), "E": ("est", "估算库"), "G": ("guides", "攻略库")}


def check(trip: Path, files: list[Path]) -> dict[str, list[str]]:
    import facts as FA
    libs = {k: {r["id"]: r for r in F.read_lib(F.shared(kind, trip)) if r.get("id")} for k, (kind, _) in LIB.items()}
    try:
        ctx = FA.trip_ctx(trip)
    except (FileNotFoundError, ValueError):
        ctx = None                      # 评审 / 复盘没有需求单：只查在不在库里
    out = {"missing": [], "unusable": [], "mismatch": [], "unsourced": []}
    for f in files:
        seen = set()
        stay_cols: set[int] = set()
        for ln_no, ln in body_lines(f.read_text(encoding="utf-8")):
            if not ln.lstrip().startswith("|"):
                stay_cols = set()
            elif not stay_cols and not re.fullmatch(r"[\s|:\-]+", ln):
                hdr = [c.strip() for c in ln.strip().strip("|").split("|")]
                stay_cols = {i for i, c in enumerate(hdr) if c in ("时长", "停留", "停留时长", "待多久")} or {-1}
            line_ids = [m.group(0) for m in ID_RE.finditer(ln)]
            ln = drop_stay(ln, stay_cols)
            for rid in dict.fromkeys(line_ids):
                if rid in seen:
                    continue
                seen.add(rid)
                rec = libs[rid[0]].get(rid)
                if rec is None:
                    out["missing"].append(f"{f.name}:{ln_no}  {rid} 不在{LIB[rid[0]][1]}里")
                elif rid[0] == "F" and ctx is not None:
                    ok, why = FA.usable(rec, ctx)
                    if not ok:
                        out["unusable"].append(f"{f.name}:{ln_no}  {rid}（{rec.get('object', '')}·{rec.get('item', '')}）这一趟不能用：{why}")
            for seg in segments(ln):
                if "未核实" in seg or not unit_nums(seg):
                    continue
                ids = [m.group(0) for m in ID_RE.finditer(seg)] or line_ids   # 这一句没编号，就按这一行的编号对
                if not ids:
                    if not SOURCED_RE.search(seg):
                        out["unsourced"].append(f"{f.name}:{ln_no}  {seg.strip()[:80]}")
                    continue
                recs = [libs[r[0]][r] for r in dict.fromkeys(ids) if r in libs[r[0]]]
                if not recs:
                    continue
                pool = " ".join(rec_text(r) for r in recs)
                have = nums(pool)
                lost = sorted({n for n in unit_nums(seg) if n not in have and not derived(n, seg, have)})
                if lost:
                    out["mismatch"].append(f"{f.name}:{ln_no}  {'、'.join(lost)} 在 {'、'.join(r['id'] for r in recs)} 的结论和原话里都没有｜{seg.strip()[:60]}")
    return out


TITLES = {"missing": "编号不在库里", "unusable": "这一趟不能用", "mismatch": "数字和它引的编号对不上（可能挂错了编号）",
          "unsourced": "带单位的数字没引任何编号（可能是凭记忆写的）"}


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    trip = Path(sys.argv[1]).resolve()
    files = [Path(x).resolve() for x in sys.argv[2:]] or [trip / n for n in PRODUCTS if (trip / n).is_file()]
    if not files:
        print(f"{trip} 里没有成品文件（{' / '.join(PRODUCTS)}）")
        return 2
    try:
        probs = check(trip, files)
    except FileNotFoundError as e:
        print(f"❌ {e}")
        return 2
    print("查了：" + "、".join(f.name for f in files))
    if any(probs.values()):
        for k, title in TITLES.items():
            if probs[k]:
                print(f"\n{title}（{len(probs[k])}）：\n" + "\n".join("  " + p for p in probs[k]))
        print("\n把上面原样给用户看，用选择题问：重抓这几条 / 在成品里改成「未核实」/ 带着问题交付。用户答了再改，不要自己先改（换写法躲检查也算）。")
        return 1
    print("✅ 引用的 F- / E- / G- 都在共用库里、这一趟能用，数字对得上，没有无出处的数字")
    return 0


if __name__ == "__main__":
    sys.exit(main())
