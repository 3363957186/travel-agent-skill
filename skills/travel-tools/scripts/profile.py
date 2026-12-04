#!/usr/bin/env python3
"""档案确认：开工前列出本次要用到、但"未确认"或"太久没确认"的档案条目；用户确认后由本脚本记确认日期。

为什么：档案是一次性蒸馏出来的，写错了、过时了也会一直被当成硬规则用。
每次开工先把可疑的条目拎出来，用选择题问一遍；确认过的记日期，3 个月后再问。

用法:
    python3 scripts/profile.py review <工作区>/travel-profile [--people 同伴C,同伴B] [--months 3]
        # 列出要问的条目：☐ 未确认的一律列；有编号的规则（R/D/U/O、同行人 R1…）超过 N 个月没确认的列
    python3 scripts/profile.py confirm <档案文件> R1 R2 … --how "本人确认"|"本人转述"
        # 用户在选择题里确认"没问题"之后，记确认日期（写在档案末尾的「确认日期」表里，不动规则正文）

规则正文要改（用户在选择题里说"这条不对"）：先把改动写成 diff 给用户看，用户选"确认写入"后再用编辑工具改，
并在档案的版本记录里加一行；同行人的改动标「本人转述，日期」，改硬约束（体力、过敏、不去的地方）前多问一句
"要不要先问问 TA"。改 travel-profile/ 之前要给 diff、用选择题确认。

退出码: 0 = 正常; 2 = 用法错误。
"""
from __future__ import annotations

import re
import sys
from datetime import date, datetime
from pathlib import Path

CONFIRM_HEAD = "## 确认日期"
ID_RE = re.compile(r"^\|\s*~?~?([RDUOM]\d+)~?~?\s*\|")


def opts(argv: list[str], names: tuple[str, ...]) -> tuple[dict, list[str]]:
    o, rest, i = {}, [], 0
    while i < len(argv):
        if argv[i] in names and i + 1 < len(argv):
            o[argv[i]] = argv[i + 1]
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    return o, rest


def base_date(text: str, path: Path) -> date:
    """没有单独确认记录的条目，按档案的版本日期算（取文件里出现的最晚的 YYYY-MM-DD 版本日期）。"""
    ds = re.findall(r"(?:版本|v\d+(?:\.\d+)?)[^\n]{0,20}?(\d{4}-\d{2}-\d{2})", text)
    if ds:
        return max(datetime.strptime(d, "%Y-%m-%d").date() for d in ds)
    return date.fromtimestamp(path.stat().st_mtime)


def confirmed(text: str) -> dict[str, tuple[date, str]]:
    out = {}
    if CONFIRM_HEAD not in text:
        return out
    for ln in text.split(CONFIRM_HEAD, 1)[1].splitlines():
        m = re.match(r"^\|\s*([^|]+?)\s*\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*([^|]*?)\s*\|", ln)
        if m:
            out[m.group(1)] = (datetime.strptime(m.group(2), "%Y-%m-%d").date(), m.group(3))
    return out


def items(text: str) -> list[tuple[str, str, bool]]:
    """(键, 一行摘要, 是否 ☐)。键：规则编号，或"<小节>·<项>"（表格第一列）。"""
    out, section = [], ""
    for ln in text.split(CONFIRM_HEAD, 1)[0].splitlines():
        if ln.startswith("## "):
            section = re.sub(r"^[一二三四五六七八九十]+、", "", ln[3:].strip()).strip()
            continue
        if section.startswith("版本") or not ln.startswith("|") or re.match(r"^\|[\s:|-]+\|$", ln.strip()):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[0] in ("ID", "项", "模式", "场景", "版本"):
            continue
        m = ID_RE.match(ln)
        key = m.group(1) if m else f"{section}·{cells[0]}"
        if cells[0].startswith("~~"):
            continue                                   # 作废的规则不问
        summary = re.sub(r"\*\*", "", " ｜ ".join(cells[1:3]))[:90]
        out.append((key, summary, "☐" in ln))
    return out


def cmd_review(argv: list[str]) -> int:
    o, rest = opts(argv, ("--people", "--months"))
    if not rest:
        print("用法：profile.py review <工作区>/travel-profile [--people A,B] [--months 3]")
        return 2
    root = Path(rest[0])
    months = int(o.get("--months", "3"))
    files = [root / "self.md"] + [root / "people" / f"{n.strip()}.md" for n in o.get("--people", "").split(",") if n.strip()]
    today = date.today()
    total = 0
    for f in files:
        if not f.is_file():
            print(f"## {f.name}：❌ 找不到（同行人没有档案就按保守默认，并在档案确认题里问要不要建）")
            continue
        text = f.read_text(encoding="utf-8")
        base, conf = base_date(text, f), confirmed(text)
        todo_open, todo_old = [], []
        for key, summary, is_open in items(text):
            if is_open:
                todo_open.append((key, summary))
                continue
            if not re.fullmatch(r"[RDUOM]\d+", key):
                continue                                # 只有带编号的规则按时间复查；表格杂项只查 ☐
            last = conf.get(key, (base, "档案版本日期"))[0]
            age = (today.year - last.year) * 12 + today.month - last.month - (today.day < last.day)
            if age >= months:
                todo_old.append((key, summary, last))
        print(f"## {f.parent.name + '/' if f.parent.name == 'people' else ''}{f.name}"
              f"（版本日期 {base}；{len(conf)} 条有单独确认记录）")
        for key, summary in todo_open:
            print(f"  ☐ {key}：{summary}")
        for key, summary, last in todo_old:
            print(f"  ⏰ {key}（上次确认 {last}，超过 {months} 个月）：{summary}")
        if not todo_open and not todo_old:
            print("  ✅ 没有要问的条目")
        total += len(todo_open) + len(todo_old)
    print(f"\n共 {total} 条可问。只挑会影响这一趟的问（这次要拿来筛地方、排强度的），用选择题问："
          "每条 没问题 / 要改（说怎么改）/ 不知道（保持 ☐，按保守默认）。答完之前不要生成池子。")
    print("没问题的：profile.py confirm <档案> <ID…> --how 本人确认；要改的：先给 diff，用户确认写入后再改。")
    return 0


def cmd_confirm(argv: list[str]) -> int:
    o, rest = opts(argv, ("--how",))
    if len(rest) < 2 or "--how" not in o:
        print("用法：profile.py confirm <档案文件> R1 R2 … --how 本人确认|本人转述")
        return 2
    f = Path(rest[0])
    if not f.is_file() or "travel-profile" not in f.resolve().parts:
        print("❌ 只能确认工作区 travel-profile/ 下的档案")
        return 2
    text = f.read_text(encoding="utf-8")
    its = items(text)
    keys = {k for k, _, _ in its}
    opened = [k for k, _, o in its if o and k in rest[1:]]
    if opened:
        print(f"❌ {'、'.join(opened)} 是 ☐（没有值）：用户给了值就是改正文——先给 diff，确认写入后用编辑工具改，"
              "并在版本记录加一行；用户说不知道就保持 ☐")
        return 2
    unknown = [k for k in rest[1:] if k not in keys]
    if unknown:
        print(f"❌ 档案里没有这些条目：{'、'.join(unknown)}（用 review 输出里的键，如 R4、基本信息·体力）")
        return 2
    conf = confirmed(text)
    for k in rest[1:]:
        conf[k] = (date.today(), o["--how"])
    table = [CONFIRM_HEAD, "", "> 由 `scripts/profile.py confirm` 维护：用户在档案确认题里确认过的条目。没列在这里的，按档案版本日期算。",
             "", "| 条目 | 最后确认 | 方式 |", "|---|---|---|"]
    table += [f"| {k} | {d} | {how} |" for k, (d, how) in sorted(conf.items())]
    head = text.split(CONFIRM_HEAD, 1)[0].rstrip("\n")
    f.write_text(head + "\n\n" + "\n".join(table) + "\n", encoding="utf-8")
    print(f"✅ {f.name}：记录确认 {'、'.join(rest[1:])}（{date.today()}，{o['--how']}）")
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    fn = {"review": cmd_review, "confirm": cmd_confirm}.get(sys.argv[1])
    if not fn:
        print(__doc__)
        return 2
    return fn(sys.argv[2:])


if __name__ == "__main__":
    sys.exit(main())
