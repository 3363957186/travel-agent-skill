#!/usr/bin/env python3
"""流程脚本：提醒每一步做什么、读哪份说明书，记下用户在确认点的选择（v0.9 起只提醒，不检查、不拦截）。

每一步先跑 next，照它说的做；做完跑 done（往下走；会顺手跑这一步要用的工具，比如 filter.py，把结果打出来）；
确认点问完用户跑 record（照用户原选择写）；用户改了需求单跑 revise。
产出好不好由用户在确认点判断；交付前 factcheck.py 对账事实。

用法:
    python3 scripts/flow.py new --kind 地点推荐 --window 2027-02-06..2027-02-13 --scope 出国
    python3 scripts/flow.py new --kind 旅游攻略 --window … --scope 泉州 [--from-trip trips/<阶段一文件夹>]
    python3 scripts/flow.py new --kind 评审|复盘 --window … --scope …
    python3 scripts/flow.py next   <本趟文件夹>
    python3 scripts/flow.py done   <本趟文件夹>
    python3 scripts/flow.py record <本趟文件夹> --answer "<用户在选择题里的原选择>" [--go 选项] [--party …] [--picked …] [--picks …]
    python3 scripts/flow.py revise <本趟文件夹> N3 "<新内容>" --why "<用户怎么说的>" [--hard "hard_flight_h: 10 (N3)"]
    python3 scripts/flow.py status <本趟文件夹>

本趟文件夹：trips/<窗口起始日>-<范围>-<序号>/，里面放 state.json、需求单.md、海选池.md、过滤结果.md、候选.md、
玩法清单.md、行程.md……重跑就开新文件夹（序号自动加），判断不跨趟复用；事实在 trips/_facts/ 共用。

退出码: 0 = 正常; 1 = 工具出错 / 用法不对（比如在确认点用 done）; 2 = 用法错误。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

SK = Path(__file__).resolve().parents[1]          # travel-tools（共用脚本、数据、共用说明书）
SC = SK / "scripts"
SKILLS = SK.parent                                 # 包里的各个 skill 目录（v0.8 拆包）
DOC = {p.name: p for p in sorted(SKILLS.glob("*/references/*.md"))}


def docs(text: str) -> str:
    """把「references/xxx.md」「SKILL.md「档案」」换成拆包后的实际路径（绝对路径，避免软链接下相对路径解析错）。"""
    text = re.sub(r"references/([a-z-]+\.md)", lambda m: str(DOC.get(m.group(1), m.group(0))), text)
    return text.replace("SKILL.md「档案」", f"{SKILLS / 'travel-profile' / 'SKILL.md'}「有没有档案」")
sys.path.insert(0, str(SC))
import fetch as F  # noqa: E402
from md import load_pool, parse_front_matter  # noqa: E402

PY = "python3"

# ---------------------------------------------------------------- 步骤表

COMMON = ["名单", "档案确认", "需求单", "需求单定稿"]
FLOWS = {
    "地点推荐": COMMON + ["池子", "硬条件过滤", "海选判断", "海选确认", "深挖", "写候选", "交付"],
    "旅游攻略": COMMON + ["发现", "片区勾选", "核实", "排日", "交付"],
    "旅游攻略·继承": ["补问", "需求单", "需求单定稿", "发现", "片区勾选", "核实", "排日", "交付"],
    "评审": ["读方案", "评审核实", "交付"],
    "复盘": ["抽事件", "档案diff", "交付"],
}
CONFIRM = {"名单", "档案确认", "需求单定稿", "海选确认", "补问", "片区勾选", "档案diff"}
# 确认点：--go 选项 → 去哪一步（None = 下一步）
GO = {
    "需求单定稿": {"ok": None, "改": "需求单"},
    "海选确认": {"ok": None, "补": "海选判断", "改需求单": "硬条件过滤"},
    "片区勾选": {"ok": None, "补": "发现"},
    "档案diff": {"写": None, "不写": None},
}
READ = {
    "名单": "references/group-planning.md（第 0 步）", "档案确认": "SKILL.md「档案」",
    "需求单": "references/brief.md", "补问": "references/brief.md「两个阶段」",
    "池子": "references/destinations.md「池子」", "海选判断": "references/destinations.md「海选判断」",
    "海选确认": "references/destinations.md「海选确认」", "深挖": "references/delegation.md",
    "写候选": "references/destinations.md「候选正文」",
    "发现": "references/discovery.md", "片区勾选": "references/discovery.md「片区勾选」",
    "核实": "references/delegation.md", "排日": "references/planning.md",
    "读方案": "references/review.md",
    "评审核实": "references/delegation.md", "抽事件": "references/retro.md", "档案diff": "references/retro.md",
}


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load(trip: Path) -> dict:
    p = trip / "state.json"
    if not p.is_file():
        raise FileNotFoundError(f"{trip} 不是本趟文件夹（没有 state.json）：先 flow.py new")
    return json.loads(p.read_text(encoding="utf-8"))


def save(trip: Path, st: dict) -> None:
    (trip / "state.json").write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def steps(st: dict) -> list[str]:
    return FLOWS[st["flow"]]


def log(st: dict, event: str, **kw) -> None:
    st.setdefault("history", []).append({"t": now(), "step": st["step"], "event": event, **kw})


def move(st: dict, to: str | None) -> None:
    seq = steps(st)
    st["step"] = seq[seq.index(st["step"]) + 1] if to is None else to
    st["entered_at"] = now()
    st["brief_rev_at_enter"] = st.get("brief_rev", 0)


def run(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    return r.returncode, (r.stdout + r.stderr).strip()


def sh(*parts: str) -> str:
    return " ".join(f'"{p}"' if (not p or re.search(r"[^\w./:@=,+×-]", p)) else p for p in parts)


def script(name: str) -> str:
    return str(SC / name)


# ---------------------------------------------------------------- 模板

BRIEF_TMPL = """---
window: {window}
days: {days}
from: ☐
party: [☐]
budget: ☐
stage: {stage}
# hard_flight_h: 8 (N3)      用户给了单程飞行上限才写；filter.py 按它过滤
---

# 需求单 · {window} · {scope}

| ID | 项 | 内容 | 怎么来的 |
|---|---|---|---|

本趟用到的档案规则：☐

## 修订记录

| 日期 | 条目 | 改成 | 原因 | 受影响的结论 |
|---|---|---|---|---|
"""

CAND_TMPL = """---
window: {window}
days: {days}
from: {frm}
party: [{party}]
budget: {budget}
candidates: []
picked: []
checked_at: {today}
pool: 海选池.md
scope: [{scope}]
facts: ../_facts/事实.jsonl
estimates: ../_facts/估算.jsonl
guides: ../_facts/攻略.jsonl
brief: 需求单.md
---

# {window} · {scope} · 候选

## 结论

（深挖之后再写）

## 主题

（引需求单 N1、N2）

## 海选（只判断过了硬条件的；过滤掉的见 过滤结果.md）

| 候选 | 来源 | 进池理由 | 结果 | 依据 |
|---|---|---|---|---|

## 假设

| ID | 假设 | 影响了哪些地方 | 用户选择 |
|---|---|---|---|

## 确认记录

| 轮次 | 排除 | 补入 | 补齐方式 | 用户选择 |
|---|---|---|---|---|

## 深挖

| 候选 | 代表玩法 | 推荐来源 | 推翻风险 | 依据 |
|---|---|---|---|---|
"""


def days_of(window: str) -> int:
    a, z = (datetime.strptime(x, "%Y-%m-%d").date() for x in window.split(".."))
    return (z - a).days + 1


def brief_fm(trip: Path) -> dict:
    fm, _, _ = parse_front_matter((trip / "需求单.md").read_text(encoding="utf-8"))
    return fm or {}


# ---------------------------------------------------------------- 每一步：做什么

def instructions(trip: Path, st: dict) -> list[str]:
    s, T = st["step"], str(trip)
    L: list[str] = []
    if s == "名单":
        L += ["问用户这次谁去（选择题，列出 travel-profile/people/ 里已有的人 + 「还有别人」+「还不确定」）。",
              "名单里有档案里没有的人：按 references/onboarding.md「加同行人」6 题建档，写进 travel-profile/people/<名字>.md（写之前给用户看 diff）。",
              f"答完：{sh(PY, script('flow.py'), 'record', T, '--answer', '<用户原选择>', '--party', 'self,名字,待定×2')}"]
    elif s == "档案确认":
        ppl = ",".join(p for p in st.get("party", []) if p != "self" and "待定" not in p)
        L += [f"跑 {sh(PY, script('profile.py'), 'review', '<工作区>/travel-profile', '--people', ppl or '（无）')}，"
              "只挑会影响这一趟的条目问（体力、签证、不去的地方…），用不上的不问；本人的档案也要过。",
              "每条三选一：没问题 / 要改（怎么改）/ 不知道。要改的先给 diff，用户同意再写档案。",
              "profile.py 列出几条就问几条；一条都没有，也要告诉用户「档案里没有要确认的」，让他选「照用 / 要改」。",
              f"答完：{sh(PY, script('flow.py'), 'record', T, '--answer', '<用户原选择>')}"]
    elif s == "需求单":
        L += [f"编辑 {trip / '需求单.md'}（模板已建好）。每一项都要问过用户：没想好的给 2–4 个具体对比选项；",
              "用户没说过的内容不许写进 N 条目——你的推断写进候选.md 的「假设」。",
              "用户给了单程飞行上限，就在 front matter 写 hard_flight_h: <小时> (<N 编号>)。",
              f"写完：{sh(PY, script('flow.py'), 'done', T)}"]
    elif s == "补问":
        L += ["阶段一的需求单已继承。先列出继承了哪些（天数、同行、出发地、强度…各一行），这些不再问；",
              "只补问攻略特有的三项：几点起、每天走多少、晚上安不安排（对比选项）。",
              f"答完：{sh(PY, script('flow.py'), 'record', T, '--answer', '<用户原选择>')}，然后把答案写进需求单"]
    elif s == "需求单定稿":
        L += ["把需求单的整张 N 表原样贴进对话（不写摘要），一题确认：没问题 / 要改哪条。",
              f"没问题：{sh(PY, script('flow.py'), 'record', T, '--answer', '<原选择>', '--go', 'ok')}",
              f"要改：  {sh(PY, script('flow.py'), 'record', T, '--answer', '<原选择>', '--go', '改')}（回到需求单）"]
    elif s == "池子":
        scope = st["scope"]
        L += [f"生成池子（写进 {trip / '海选池.md'}，不许先在脑子里挑名字）：",
              f"  出国：{sh(PY, script('regions.py'), '<洲>', '--pool', str(trip / '海选池.md'))}，六个洲各跑一次",
              *([f"  国内：{sh(PY, script('regions.py'), '中国', '--section', 'Regions', '--pool', str(trip / '海选池.md'))}（34 个省），"
                 f"主题过关的省再 {sh(PY, script('regions.py'), '<省>', '--section', 'Cities', '--section', 'Other', '--pool', str(trip / '海选池.md'))}"]
                if scope in ("国内", "中国") else
                [f"  国家/省：{sh(PY, script('regions.py'), scope, '--section', 'Regions', '--section', 'Cities', '--section', 'Other', '--pool', str(trip / '海选池.md'))}"]),
              "需求单写了 hard_flight_h：确认工作区 trips/ 里有本航季的直飞清单（routes.py build）。",
              f"完成：{sh(PY, script('flow.py'), 'done', T)}"]
    elif s == "硬条件过滤":
        L += [f"不用你做什么：{sh(PY, script('flow.py'), 'done', T)} 会跑 filter.py，生成 过滤结果.md 和 filter.json。"]
    elif s == "海选判断":
        fj = trip / "filter.json"
        fd = json.loads(fj.read_text(encoding="utf-8")) if fj.is_file() else {}
        passed, via = fd.get("passed", []), fd.get("via", {})
        L += [f"在 {trip / '候选.md'} 的海选表里只判断过了硬条件的 {len(passed)} 个：" + "、".join(passed),
              *(["这几个不在直飞清单里、靠共用库的直飞事实过的，留下时「依据」列写上：" +
                 "、".join(f"{k} {v}" for k, v in via.items())] if via else []),
              "每条：留下 / 砍 / 待定 / 备选 / 并入（某候选）；理由引需求单 N、档案编号或事实 F-xxx。",
              "要拿事实砍或待定的：先 facts.py find 查共用库；没有的写进派活指令，派一个筛选子 agent（references/delegation.md），等它交回再填。",
              "筛选子 agent 没交回，不要 done：待定的那几条要带着它查到的结果进确认点。",
              "你的推断（用户没说过的）写进「假设」表，确认点逐条问。"]
        if st.get("stale"):
            L.append("⚠️ 需求单改过，这些判断引用了被改的条目，看一眼要不要改：" + "、".join(st["stale"]))
        L.append(f"写完：{sh(PY, script('flow.py'), 'done', T)}")
    elif s == "海选确认":
        fj = trip / "filter.json"
        near = json.loads(fj.read_text(encoding="utf-8")).get("near", []) if fj.is_file() else []
        L += ["问之前先把海选表的摘要列给用户（文字，不用他回答），附 候选.md 路径：",
              "  留下 / 备选 / 待定：每个一行（名字 + 一句理由 + 依据编号；待定附筛选子 agent 查到的）；",
              "  砍掉的按理由分组：每组几条、举几个名字、理由原文和依据，不逐条列。",
              "一次选择题，几题放一起：",
              "  ① 留下的里面排除哪些（多选，不勾 = 都留）",
              "  ② 剩下不到 3 个、或想换的：补不补（不补 / 从备选补 / 重筛）",
              "  ③ 假设表逐条：每条一个「A1 不对」选项 + 「都对」",
              "  ④ 再挑 3–5 个进深挖（可放在下一轮）",
              "  ⑤ 备选和待定里要捞回哪些（多选）；砍掉的组里要整组捞回哪些（多选，捞回的进重筛）"]
        if near:
            L.append("  ⑤ 差一点就进（硬条件只超一点）：" + "、".join(f"{n['name']}（超 {n['over']:g} 小时）" for n in near)
                     + "——问要不要放宽，选项写清放宽到多少会进哪些")
        L += [f"确认深挖名单：{sh(PY, script('flow.py'), 'record', T, '--answer', '<原选择>', '--go', 'ok', '--picked', 'A,B,C')}",
              f"要补 / 假设被否：{sh(PY, script('flow.py'), 'record', T, '--answer', '<原选择>', '--go', '补')}",
              f"放宽了需求单（比如时长）：先 {sh(PY, script('flow.py'), 'revise', T, 'N3', '<新内容>', '--why', '<用户原话>', '--hard', 'hard_flight_h: 10 (N3)')}，"
              f"再 {sh(PY, script('flow.py'), 'record', T, '--answer', '<原选择>', '--go', '改需求单')}",
              "每轮都在 候选.md「确认记录」照用户的选择写一行。"]
    elif s == "深挖":
        L += [f"先跑 {sh(PY, script('facts.py'), 'need', T, '--for', 'deep')}：列出每个候选五类事实里哪些共用库已有、哪些要抓（写进 事实清单.md）。",
              "一个候选派一个深挖子 agent（references/delegation.md 的模板），把 事实清单.md 里它那几行原样贴进指令。",
              "子 agent 交回什么，就原样贴进 " + str(trip / '候选.md') + " 的「## 深挖」：不改写、不总结，「未核实」照写。",
              "深挖完不再问用户，直接写候选；被推翻的玩法、整个去不了的候选都照写进候选正文和结论。",
              f"都交回了：{sh(PY, script('flow.py'), 'done', T)}"]
    elif s == "写候选":
        L += [f"写 {trip / '候选.md'} 的候选正文、结论、推荐、否决、待确认：只引事实 F-xxx 和 LP G-xxx；",
              "事实只引深挖交回的 F-xxx / E-xxx / G-xxx；没查到的写「未核实」，不自己补。",
              f"写完：{sh(PY, script('flow.py'), 'done', T)}"]
    elif s == "发现":
        first = ("先 lp.py find / list；LP 未收录，派一个发现子 agent（find-…，references/delegation.md）去官方文旅、景区官网列点并记事实。"
                 if (SC / "lp.py").exists() else
                 "没有 lp.py（公开版不带 LP）：直接派一个发现子 agent（find-…，references/delegation.md）去官方文旅、景区官网列点并记事实。")
        L += [first,
              "派出去以后等它交回再写：你自己不抓页面（fetch.py read 也不用），只用共用库和子 agent 交回的。",
              f"写 {trip / '玩法清单.md'}（references/discovery.md）：分类清单的表格要有「片区」列（同一片区的点放一起，片区勾选按它分题）。",
              f"写完：{sh(PY, script('flow.py'), 'done', T)}"]
    elif s == "片区勾选":
        L += ["每个片区一题多选：列这个片区 3–6 个点，选项描述只写官方介绍或 LP 推荐（带 F- / G- 编号）；",
              "「最好看」「最值得」这类判断不写进描述，写进推荐项的理由（「（推荐）因为…」）。勾中的进行程。",
              f"答完：{sh(PY, script('flow.py'), 'record', T, '--answer', '<原选择>', '--go', 'ok', '--picks', '片区A:点1,点2;片区B:点3')}",
              f"要补点：{sh(PY, script('flow.py'), 'record', T, '--answer', '<原选择>', '--go', '补')}"]
    elif s == "核实":
        L += [f"先跑 {sh(PY, script('facts.py'), 'need', T, '--for', 'verify')}：勾中的点哪些开放/预约/关闭已在共用库。",
              "「要抓」不是 0 就派一个核实子 agent（references/delegation.md），只查要抓的那几行；不派就 done 不行。备选只标「未核实」。",
              "子 agent 交回的原样用；还缺的在行程里写「未核实」，交付时告诉用户。",
              f"交回后：{sh(PY, script('flow.py'), 'done', T)}"]
    elif s == "排日":
        L += [f"先跑 {sh(PY, script('days.py'), 'group', T)}：按坐标把勾中的点分成「一天走得完」的组，并报跨区跳跃。",
              f"你只决定哪组放哪天、组内顺序；写 {trip / '行程.md'}（references/planning.md）。",
              f"写完：{sh(PY, script('flow.py'), 'done', T)}（会跑 days.py check，把漏排的点、跨区跳跃打出来）"]
    elif s == "读方案":
        L += [f"按 references/review.md 写 {trip / '评审.md'}；要核实的事实列出来。", f"写完：{sh(PY, script('flow.py'), 'done', T)}"]
    elif s == "评审核实":
        L += [f"{sh(PY, script('facts.py'), 'need', T, '--for', '对象:项,项;…')} 查共用库，缺的派核实子 agent。",
              f"完成：{sh(PY, script('flow.py'), 'done', T)}"]
    elif s == "抽事件":
        L += [f"按 references/retro.md 从游记抽事件，写 {trip / '复盘.md'}，并列出要改的档案 diff。", f"写完：{sh(PY, script('flow.py'), 'done', T)}"]
    elif s == "档案diff":
        L += ["把 diff 给用户：写 / 不写。", f"答完：{sh(PY, script('flow.py'), 'record', T, '--answer', '<原选择>', '--go', '写|不写')}；选「写」再改档案"]
    elif s == "交付":
        L += [f"先跑 {sh(PY, script('factcheck.py'), T)}：编号在不在库里、这一趟能不能用、数字和编号对不对得上、有没有没出处的数字。",
              "有对不上的：把输出原样给用户，问「重抓这几条 / 改成「未核实」/ 带着问题交付」，用户答了再动，不要自己先改。",
              "然后把本趟文件夹里的成品给用户（候选.md / 行程.md / 评审.md / 复盘.md）；用户要飞书就按 references/feishu.md 渲染上传。",
              "交付就是定稿，不再另问「行不行」；告诉用户哪里要改直接说，下一轮按说明书「交付之后要改」做"
              "（攻略：trip-guide/references/planning.md；去哪玩：where-to-go/references/destinations.md）。",
              f"交完：{sh(PY, script('flow.py'), 'done', T)}"]
    if s in CONFIRM:
        L.append("确认点：先用选择题问，等用户答了再 record。--answer 写用户选的选项原文或他自己打的字；没问就不许 record，不许替用户答。")
        L.append("给用户看的内容 ≤15 行就原样贴全文；更长的贴摘要 + 文件路径，摘要里每个选项涉及的对象各一行（是什么、依据编号），"
                 "不能只写结论。选项里的事实数字要带编号。推荐项排第一、标「（推荐）」；同一件事的题一起问，≤4 题。")
    return L


# ---------------------------------------------------------------- done 时顺手跑的工具（只打结果，不拦）

def on_done(trip: Path, st: dict) -> tuple[bool, str]:
    """返回 (能不能往下走, 要打给 agent 看的输出)。只有工具本身出错（没有输入、脚本报错）才停。"""
    s = st["step"]
    if s == "池子":
        ent, probs = load_pool(trip / "海选池.md")
        if not ent:
            return False, "；".join(probs) or "池子是空的"
        return True, f"池子 {len(ent)} 条" + ("\n⚠️ " + "；".join(probs) if probs else "")
    if s == "硬条件过滤":
        code, out = run([PY, script("filter.py"), str(trip)])
        if code == 0 and not (trip / "候选.md").exists():
            fm = brief_fm(trip)
            (trip / "候选.md").write_text(CAND_TMPL.format(
                window=fm.get("window", st["window"]), days=fm.get("days", days_of(st["window"])), frm=fm.get("from", ""),
                party=", ".join(fm.get("party", []) if isinstance(fm.get("party"), list) else [fm.get("party", "")]),
                budget=fm.get("budget", ""), today=date.today().isoformat(), scope=st["scope"]), encoding="utf-8")
            out += f"\n已建 {trip / '候选.md'}（模板）"
        return code == 0, out
    if s in ("深挖", "核实"):
        code, out = run([PY, script("facts.py"), "need", str(trip), "--for", "deep" if s == "深挖" else "verify"])
        if code == 1:
            out += "\n\n（上面还缺的，到确认点原样告诉用户「未核实」）"
        return code != 2, out
    if s == "排日":
        code, out = run([PY, script("days.py"), "check", str(trip)])
        return True, out
    return True, ""


# ---------------------------------------------------------------- 命令

def cmd_new(argv: list[str]) -> int:
    o, _ = F.opts(argv, ("--kind", "--window", "--scope", "--from-trip"))
    kind, window, scope = o.get("--kind"), o.get("--window", ""), o.get("--scope", "")
    if kind not in ("地点推荐", "旅游攻略", "评审", "复盘") or not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\.\d{4}-\d{2}-\d{2}", window) or not scope:
        print("用法：flow.py new --kind 地点推荐|旅游攻略|评审|复盘 --window YYYY-MM-DD..YYYY-MM-DD --scope <范围> [--from-trip <文件夹>]")
        return 2
    try:
        ws = F.ws_root()
    except FileNotFoundError as e:
        print(f"❌ {e}")
        return 2
    base = f"{window[:10]}-{re.sub(r'[^0-9A-Za-z一-鿿]+', '', scope)}"
    n = 1
    while (ws / "trips" / f"{base}-{n}").exists():
        n += 1
    trip = ws / "trips" / f"{base}-{n}"
    trip.mkdir(parents=True)
    (ws / "trips" / "_facts").mkdir(exist_ok=True)
    flow = kind
    if kind == "旅游攻略" and o.get("--from-trip"):
        src = Path(o["--from-trip"]).resolve() / "需求单.md"
        if not src.is_file():
            print(f"❌ {src} 不存在")
            return 2
        t = src.read_text(encoding="utf-8").replace("stage: 地点推荐", "stage: 旅游攻略")
        t = t.rstrip("\n") + f"\n| {date.today()} | — | 继承 | 阶段二继承自 {src.parent.name} | — |\n"
        (trip / "需求单.md").write_text(t, encoding="utf-8")
        flow = "旅游攻略·继承"
    elif kind in ("地点推荐", "旅游攻略"):
        (trip / "需求单.md").write_text(BRIEF_TMPL.format(window=window, days=days_of(window), stage=kind, scope=scope),
                                     encoding="utf-8")
    st = {"kind": kind, "flow": flow, "window": window, "scope": scope, "created": now(), "step": FLOWS[flow][0],
          "entered_at": now(), "brief_rev": 0, "answers": {}, "history": []}
    if o.get("--from-trip"):
        st["from_trip"] = str(Path(o["--from-trip"]).resolve())
    log(st, "new")
    save(trip, st)
    print(f"✅ 新建本趟文件夹：{trip}\n   流程：{' → '.join(FLOWS[flow])}\n")
    return cmd_next([str(trip)])


def cmd_next(argv: list[str]) -> int:
    if not argv:
        print("用法：flow.py next <本趟文件夹>")
        return 2
    trip = Path(argv[0]).resolve()
    st = load(trip)
    seq = steps(st)
    i = seq.index(st["step"])
    tag = "确认点" if st["step"] in CONFIRM else "步骤"
    print(f"本趟：{trip.name}（{st['kind']}）  {tag} {i + 1}/{len(seq)}：{st['step']}")
    if st["step"] in READ:
        print(f"读：{docs(READ[st['step']])}（只读这一处）")
    print("做：")
    for ln in map(docs, instructions(trip, st)):
        print("  " + ln)
    return 0


def cmd_done(argv: list[str]) -> int:
    o, rest = F.opts(argv, ())
    if not rest:
        print("用法：flow.py done <本趟文件夹>")
        return 2
    trip = Path(rest[0]).resolve()
    st = load(trip)
    if st["step"] in CONFIRM:
        print(f"❌ 现在是确认点「{st['step']}」：问完用户用 flow.py record，不用 done")
        return 1
    ok, out = on_done(trip, st)
    if out:
        print(out)
    if not ok:
        log(st, "tool-fail")
        save(trip, st)
        print(f"\n❌ 「{st['step']}」要用的工具出错了：按上面的提示处理；处理不了，把输出原样给用户")
        return 1
    log(st, "done")
    if st["step"] == "海选判断":
        st.pop("stale", None)
    if st["step"] == "交付":
        st["finished"] = now()
        save(trip, st)
        print("\n✅ 本趟完成")
        return 0
    move(st, None)
    save(trip, st)
    print("\n→ 下一步")
    return cmd_next([str(trip)])


def write_picked(trip: Path, picked: list[str]) -> None:
    p = trip / "候选.md"
    t = p.read_text(encoding="utf-8")
    t = re.sub(r"^picked:.*$", f"picked: [{', '.join(picked)}]", t, count=1, flags=re.M)
    t = re.sub(r"^candidates:.*$", f"candidates: [{', '.join(picked)}]", t, count=1, flags=re.M)
    p.write_text(t, encoding="utf-8")


def add_brief_row(trip: Path, item: str, content: str, how: str) -> str:
    p = trip / "需求单.md"
    t = p.read_text(encoding="utf-8")
    ids = [int(x) for x in re.findall(r"^\|\s*N(\d+)\s*\|", t, re.M)]
    nid = f"N{max(ids, default=0) + 1}"
    rows = list(re.finditer(r"^\|\s*N\d+\s*\|.*$", t, re.M))
    row = f"| {nid} | {item} | {content} | {how} |"
    if rows:
        t = t[:rows[-1].end()] + "\n" + row + t[rows[-1].end():]
    else:
        t = t.replace("|---|---|---|---|", "|---|---|---|---|\n" + row, 1)
    t = t.rstrip("\n") + f"\n| {date.today()} | {nid} | 新增：{content} | {how} | — |\n"
    p.write_text(t, encoding="utf-8")
    return nid


def cmd_record(argv: list[str]) -> int:
    o, rest = F.opts(argv, ("--answer", "--go", "--party", "--picked", "--picks"))
    if not rest or not o.get("--answer"):
        print("用法：flow.py record <本趟文件夹> --answer \"<用户原选择>\" [--go …] [--party …] [--picked …] [--picks …]")
        return 2
    trip = Path(rest[0]).resolve()
    st = load(trip)
    s = st["step"]
    if s not in CONFIRM:
        print(f"❌ 现在是「{s}」，不是确认点：做完用 flow.py done")
        return 1
    go = o.get("--go", "ok" if s in GO else None)
    if s in GO and go not in GO[s]:
        print(f"❌ 「{s}」的 --go 只能是：{' / '.join(GO[s])}")
        return 1
    to = GO.get(s, {}).get(go) if s in GO else None
    if go == "改需求单" and st.get("brief_rev", 0) <= st.get("brief_rev_at_enter", 0):
        print("⚠️ 选了「改需求单」，但还没跑 flow.py revise：记得把用户改的那条写进需求单")
    if s == "名单":
        party = [x.strip() for x in (o.get("--party") or "").split(",") if x.strip()]
        if not party:
            print("❌ 名单要写 --party self,名字,待定×2")
            return 1
        ws = F.ws_root(trip)
        miss = [p for p in party if p != "self" and "待定" not in p and not (ws / "travel-profile" / "people" / f"{p}.md").is_file()]
        if miss:
            print(docs(f"⚠️ 这些人还没有档案：{'、'.join(miss)}——下一步之前按 references/onboarding.md「加同行人」6 题建档（用户确认后再写）"))
        st["party"] = party
    if s == "海选确认" and go == "ok":
        picked = [x.strip() for x in (o.get("--picked") or "").split(",") if x.strip()]
        if not picked:
            print("❌ 写上用户选的深挖名单：--picked A,B,C")
            return 1
        write_picked(trip, picked)
    if s == "片区勾选" and go == "ok":
        picks = o.get("--picks", "")
        if not picks:
            print("❌ 写 --picks \"片区A:点1,点2;片区B:点3\"")
            return 1
        for part in picks.split(";"):
            if ":" in part:
                zone, pts = part.split(":", 1)
                add_brief_row(trip, f"必去（片区勾选·{zone.strip()}）", "、".join(x.strip() for x in pts.split(",") if x.strip()),
                              f"片区勾选（{date.today()}）")
    st.setdefault("answers", {}).setdefault(s, []).append({"t": now(), "answer": o["--answer"], "go": go})
    log(st, "record", go=go, answer=o["--answer"][:200])
    move(st, to)
    save(trip, st)
    print(f"✅ 记下「{s}」：{o['--answer'][:80]}{'（→ ' + (to or '下一步') + '）' if go else ''}\n")
    return cmd_next([str(trip)])


def cmd_revise(argv: list[str]) -> int:
    o, rest = F.opts(argv, ("--why", "--hard"))
    if len(rest) < 3 or not o.get("--why"):
        print("用法：flow.py revise <本趟文件夹> N3 \"<新内容>\" --why \"<用户怎么说的>\" [--hard \"hard_flight_h: 10 (N3)\"]")
        return 2
    trip, nid, content = Path(rest[0]).resolve(), rest[1], rest[2]
    st = load(trip)
    p = trip / "需求单.md"
    t = p.read_text(encoding="utf-8")
    m = re.search(rf"^\|\s*{re.escape(nid)}\s*\|([^|]*)\|([^|]*)\|([^|]*)\|", t, re.M)
    if not m:
        print(f"❌ 需求单里没有 {nid}")
        return 1
    old = m.group(2).strip()
    t = t[:m.start()] + f"| {nid} |{m.group(1)}| {content} | 用户修改（{date.today()}）：{o['--why']} |" + t[m.end():]
    if o.get("--hard"):
        k, v = o["--hard"].split(":", 1)
        if re.search(rf"^#?\s*{re.escape(k.strip())}:", t, re.M):
            t = re.sub(rf"^#?\s*{re.escape(k.strip())}:.*$", f"{k.strip()}: {v.strip()}", t, count=1, flags=re.M)
        else:
            t = t.replace("\n---\n", f"\n{k.strip()}: {v.strip()}\n---\n", 1)
    stale = []
    cand = trip / "候选.md"
    if cand.is_file():
        for ln in cand.read_text(encoding="utf-8").splitlines():
            if ln.startswith("|") and re.search(rf"\b{re.escape(nid)}\b", ln):
                name = ln.strip("| ").split("|")[0].strip()
                if name and name not in ("候选", "ID"):
                    stale.append(name)
    t = t.rstrip("\n") + f"\n| {date.today()} | {nid} | {old} → {content} | {o['--why']} | {'、'.join(stale) or '—'} |\n"
    p.write_text(t, encoding="utf-8")
    st["brief_rev"] = st.get("brief_rev", 0) + 1
    st["stale"] = sorted(set(st.get("stale", []) + stale))
    log(st, "revise", nid=nid, old=old, new=content)
    save(trip, st)
    print(f"✅ 需求单 {nid}：{old} → {content}（修订记录已加）")
    if stale:
        print("   这些判断引用了它，回到海选判断时看一眼要不要改：" + "、".join(stale))
    print("   接着用 flow.py record … --go 改需求单 退回去")
    return 0


def cmd_status(argv: list[str]) -> int:
    if not argv:
        print("用法：flow.py status <本趟文件夹>")
        return 2
    trip = Path(argv[0]).resolve()
    st = load(trip)
    seq = steps(st)
    for i, s in enumerate(seq):
        mark = "▶" if s == st["step"] and not st.get("finished") else ("✓" if i < seq.index(st["step"]) or st.get("finished") else " ")
        print(f" {mark} {i + 1:2}. {s}{'（确认点）' if s in CONFIRM else ''}")
    print(f"\n历史 {len(st.get('history', []))} 条；最近：")
    for h in st.get("history", [])[-6:]:
        print(f"   {h['t'][11:19]} {h['step']} {h['event']} {h.get('go') or ''} {h.get('answer', '')[:40]}")
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 2
    fn = {"new": cmd_new, "next": cmd_next, "done": cmd_done, "record": cmd_record,
          "revise": cmd_revise, "status": cmd_status}.get(sys.argv[1])
    if not fn:
        print(__doc__)
        return 2
    try:
        return fn(sys.argv[2:])
    except (FileNotFoundError, ValueError, KeyError) as e:
        print(f"❌ {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
