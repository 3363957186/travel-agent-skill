#!/usr/bin/env bash
# 发布前自检：真打一个包，解压后查文件名 + 文件内容。
# 用法：bash check-pack.sh
set -euo pipefail
cd "$(dirname "$0")"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

npm pack --pack-destination "$tmp" --cache "${TMPDIR:-/tmp}/npm-cache" >/dev/null 2>&1
tar -xzf "$tmp"/*.tgz -C "$tmp"
pkg="$tmp/package"

fail=0

# 个人信息：app id、open id、本机路径。
# 你自己的姓名、同伴名字、租户域名写进仓库根目录的 .pii.local（每行一个正则，不进仓库、不进包），这里会一起查。
PII='cli_[0-9a-f]{10,}|ou_[0-9a-f]{8,}|/Users/|/home/[a-z]'
# 你自己去过的地名（只在 data/ 之外查）写进 .trip.local（每行一个），没有就不查。
TRIP='^$a'
[ -f .pii.local ] && PII="$PII|$(grep -v '^\s*$' .pii.local | paste -sd'|' -)"
[ -f .trip.local ] && TRIP="$(grep -v '^\s*$' .trip.local | paste -sd'|' -)"

echo "== 文件清单 =="
find "$pkg" -type f | sed "s|$pkg/||" | sort
echo

echo "== 文件名 =="
# skills/travel-profile/ 是技能本身（只带 self.example.md 和 _template.md），不算个人档案
if find "$pkg" -type f | sed "s|$pkg/||" | grep -E 'self\.md$|(^|/)travel-profile/|travel-map|candidate-pool|e2e/runs|feishu\.local' | grep -vE '^skills/travel-profile/(SKILL\.md|references/[a-z-]+\.md|profiles/self\.example\.md|profiles/people/_template\.md)$'; then
  echo "❌ 发布包里有个人文件"; fail=1
else
  echo "✅ 没有个人文件"
fi
echo

# 包里的 skills/ 就是整包上传时的内容，所以这一条同时覆盖两种发布方式
echo "== 内容（含技能目录）=="
if grep -rInE "$PII" "$pkg"; then
  echo "❌ 上面这些行含个人信息"; fail=1
else
  echo "✅ 内容里没有个人信息"
fi
if grep -rInE "$TRIP" "$pkg" --exclude-dir=data --exclude="*海选池.md"; then
  echo "❌ 上面这些行含作者专属地名"; fail=1
else
  echo "✅ data/ 和工具生成的池子之外，没有作者专属地名"
fi
echo

echo "== 脚本语法 =="
for s in md.py factcheck.py check_links.py fetch.py routes.py profile.py render_feishu.py regions.py build_data.py poi_search.py lp.py facts.py filter.py flow.py days.py; do
  f="$pkg/skills/travel-tools/scripts/$s"
  # lp.py 可选：公开版不带
  if [ "$s" = lp.py ] && [ ! -f "$f" ]; then echo "  ➖ lp.py 不在包里（可选）"; continue; fi
  if [ -f "$f" ] && python3 -c "import ast,sys;ast.parse(open(sys.argv[1]).read())" "$f"; then
    echo "  ✅ $s"
  else
    echo "  ❌ 缺 $s 或有语法错误"; fail=1
  fi
done
echo "== 技能包结构 =="
for s in where-to-go trip-guide trip-review trip-retro travel-profile; do
  f="$pkg/skills/$s/SKILL.md"
  if [ -f "$f" ] && head -3 "$f" | grep -q "^name: $s$"; then echo "  ✅ $s/SKILL.md"; else echo "  ❌ 缺 $s/SKILL.md 或 name 不对"; fail=1; fi
done
if [ -f "$pkg/skills/travel-tools/SKILL.md" ]; then echo "  ❌ travel-tools 不该有 SKILL.md（它不是单独触发的技能）"; fail=1; fi
# 共用规则一字不差
n=$(for s in where-to-go trip-guide trip-review trip-retro; do sed -n '/^<!-- 共用规则：/,/^<!-- 共用规则结束 -->/p' "$pkg/skills/$s/SKILL.md" | shasum; done | sort -u | wc -l | tr -d ' ')
if [ "$n" = "1" ] && grep -q "共用规则结束" "$pkg/skills/where-to-go/SKILL.md"; then echo "  ✅ 四个任务技能的共用规则一致"; else echo "  ❌ 四个任务技能的共用规则不一致"; fail=1; fi
# flow.py 指到的说明书、说明书之间的相对链接都要存在
if python3 - "$pkg/skills" <<'PYL'; then echo "  ✅ flow.py 和说明书里引用的文件都在"; else echo "  ❌ 有引用指向不存在的文件"; fail=1; fi
import re, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / "travel-tools" / "scripts"))
import flow
bad = []
for k, v in flow.READ.items():
    for m in re.findall(r"/[^（「 ]+\.md", flow.docs(v)):
        if not Path(m).exists(): bad.append(f"flow READ {k}: {m}")
src = (root / "travel-tools" / "scripts" / "flow.py").read_text(encoding="utf-8")
for name in set(re.findall(r"references/([a-z-]+\.md)", src)):
    if name != "xxx.md" and name not in flow.DOC: bad.append(f"flow.py: references/{name}")
for md in root.glob("*/references/*.md"):
    for rel in re.findall(r"`(\.\./[^`]+\.md)`", md.read_text(encoding="utf-8")):
        if not (md.parent / rel).resolve().exists(): bad.append(f"{md.relative_to(root)}: {rel}")
print("\n".join(bad)); sys.exit(1 if bad else 0)
PYL
# 拆包后 agent 的工作目录是工作区，不是技能目录：说明书和 SKILL.md 里的脚本、数据只能写 <工具目录>/…
bare=$(cd "$pkg/skills" && grep -rnE '(^|[^/>a-z_-])(scripts/[a-z_]+\.py|data/[a-z-]+\.tsv)|<技能目录>/scripts' --include='*.md' . | grep -v '^./travel-tools/data/README.md' || true)
if [ -z "$bare" ]; then echo "  ✅ 说明书里的脚本 / 数据路径都写成 <工具目录>/…"; else echo "$bare"; echo "  ❌ 上面这些还是拆包前的相对路径，agent 照抄会找不到"; fail=1; fi
echo "== 内置名录 =="
if grep -q "UN M49" "$pkg/skills/travel-tools/data/world.tsv"; then echo "  ✅ world.tsv 来自 UN M49"; else echo "  ❌ world.tsv 不是 build_data.py 从 M49 生成的"; fail=1; fi
for f in world china japan aliases wv-filter official-domains hubs intl-stations; do
  d="$pkg/skills/travel-tools/data/$f.tsv"
  n=$([ -f "$d" ] && grep -c $'\t' "$d" || echo 0)
  if [ "$n" -gt 0 ]; then echo "  ✅ $f.tsv（$n 条）"; else echo "  ❌ 缺 $f.tsv 或为空"; fail=1; fi
done
echo

echo "== 工具回归 =="
sk="$pkg/skills/travel-tools"
if python3 - "$sk/scripts" <<'PYT' >/dev/null; then echo "  ✅ fetch.py 数字检查 / routes.py 航季与时长 / render_feishu / lp 解析"; else echo "  ❌ fetch / routes / render_feishu / lp 单元检查不通过"; fail=1; fi
import sys; sys.path.insert(0, sys.argv[1])
import fetch, routes, render_feishu
try:
    import lp
except ImportError:
    lp = None
from datetime import date
assert fetch.number_gap("杭州直飞曼谷 FD497、SL921、JD419", "JD419 0835 1145")
assert not fetch.number_gap("2 月中到 5 月为旱季", "Summer runs from mid-February to May")
assert routes.season_of(date(2027, 2, 5))[1:] == (date(2026, 10, 25), date(2027, 3, 27))
assert routes.duration("2340", "0725+1", "Europe/Lisbon", date(2027, 1, 10)) == 15.8
assert routes._first_leg("上海浦东/东京") == ("上海浦东", True)
assert routes._first_leg("东京", "--") == ("东京", False)
assert not routes.coverage(["# 枢纽 SZX 深圳宝安：实时动态抽样，未抽满（2/7 个星期几）"])[0]
assert routes.coverage(["# 枢纽 HGH 杭州萧山：航季时刻表，已抓"])[0]
assert fetch.cat_of({"item": "签证"})[2] == 7 and fetch.cat_of({"item": "季节"})[2] == 365
assert render_feishu.strip_ids("斯米兰开园（F-021）｜事实 F-049、F-108") == "斯米兰开园"
assert render_feishu.strip_ids("- MONA：LP 推荐，未核实（G-001）") == "- MONA：LP 推荐，未核实"
assert render_feishu.strip_ids("进山 245 元（E-001：门票 120 + 索道 125）") == "进山 245 元（门票 120 + 索道 125）"
assert render_feishu.strip_ids("竹筏（星村码头，130 元，F-742）：在运营") == "竹筏（星村码头，130 元）：在运营"
assert render_feishu.strip_ids("平均 6.9℃（F-762，未标站点）") == "平均 6.9℃（未标站点）"
assert render_feishu.strip_ids("255 元（F-748＋F-753＋E-003）") == "255 元"
if lp:
    assert lp.slug("Port Douglas") == "port-douglas"
    assert lp.article_items('<h2 class="x">4. Tour backstage at <b>Sydney Opera House</b></h2><h2>Planning tips</h2>') == [("Tour backstage at Sydney Opera House", "LP things-to-do 文章")]
    assert lp.top_places("", "Top places to visit in Hobart\n Attraction in Hobart \n Battery Point Discover \n")[0][0] == "Battery Point"
    assert lp.ART_RE.search("https://www.lonelyplanet.com/articles/top-things-to-do-in-sydney").group(1) == "sydney"
PYT
# 共用库适用条件、硬条件过滤、按坐标分组；flow.py 只提醒不拦；factcheck 对账
if python3 - "$sk/scripts" <<'PY9'; then echo "  ✅ 共用库 / filter / days 分组 / flow 走一趟（不拦）/ factcheck 对账"; else echo "  ❌ 工具回归不通过"; fail=1; fi
import json, shutil, subprocess, sys, tempfile
from datetime import datetime
from pathlib import Path
d = Path(sys.argv[1]); fx = d / "fixtures"
sys.path.insert(0, str(d))
import facts, filter as FT, days
now = datetime.now().astimezone().isoformat(timespec="seconds")
ctx = {"months": [2], "years": [2027], "seasons": ["2026冬春"], "passport": "中国普通护照"}
assert facts.usable({"item": "季节", "claim": "x", "applies": {"month": [2]}, "fetched_at": now}, ctx)[0]
assert not facts.usable({"item": "季节", "claim": "x", "applies": {"month": [7]}, "fetched_at": now}, ctx)[0]
assert not facts.usable({"item": "季节", "claim": "x", "fetched_at": now}, ctx)[0]
assert not facts.usable({"item": "签证", "claim": "x", "applies": {"passport": "中国普通护照"},
                         "fetched_at": "2026-01-01T00:00:00+08:00"}, ctx)[0]
assert FT.whole_country({"object": "叙利亚", "claim": "叙利亚全境红色（极高风险），外交部提醒中国公民近期暂勿前往"})
assert not FT.whole_country({"object": "泰国", "claim": "红色地区3个，为南部三府，提醒中国公民近期暂勿前往上述地区，其余地区蓝色"})
g = days.cluster({"A": [25.0, 98.46], "B": [25.01, 98.47], "C": [25.5, 98.9]}, 5)
assert sorted(map(sorted, g)) == [["A", "B"], ["C"]], g
ws = Path(tempfile.mkdtemp()); (ws / "trips").mkdir(); (ws / "travel-profile" / "people").mkdir(parents=True)
(ws / "travel-profile" / "self.md").write_text("# 本人\n", encoding="utf-8")
FL = [sys.executable, str(d / "flow.py")]
def run(*a, ok=True, script=FL):
    r = subprocess.run(script + list(a), capture_output=True, text=True, cwd=ws)
    assert (r.returncode == 0) == ok, (a, r.stdout[-800:])
    return r.stdout
run("new", "--kind", "地点推荐", "--window", "2027-03-20..2027-03-24", "--scope", "福建")
T = str(ws / "trips" / "2027-03-20-福建-1")
assert "还没有档案" in run("record", T, "--answer", "我和王五", "--party", "self,王五")   # 只提醒，不拦
run("done", T, ok=False)                                                                 # 确认点要 record（用法）
run("record", T, "--answer", "没问题")
Path(T, "需求单.md").write_text((fx / "需求单.md").read_text(encoding="utf-8"), encoding="utf-8")
run("done", T)
run("record", T, "--answer", "没问题", "--go", "ok")
shutil.copy(fx / "海选池.md", Path(T, "海选池.md"))
run("done", T); run("done", T)
st = json.loads(Path(T, "state.json").read_text(encoding="utf-8"))
assert st["step"] == "海选判断" and Path(T, "候选.md").is_file() and Path(T, "filter.json").is_file(), st["step"]
run("done", T)                                                                           # 海选表空着也往下走：好不好由用户判断
run("record", T, "--answer", "选泉州", "--go", "ok", "--picked", "泉州")                  # 一个也行，用户定
assert json.loads(Path(T, "state.json").read_text(encoding="utf-8"))["step"] == "深挖"
fd = ws / "trips" / "_facts"; fd.mkdir(exist_ok=True)
(fd / "事实.jsonl").write_text(
    json.dumps({"id": "F-001", "object": "泉州", "item": "季节", "claim": "x", "applies": {"month": [3]}, "fetched_at": now}, ensure_ascii=False) + "\n" +
    json.dumps({"id": "F-002", "object": "泉州", "item": "季节", "claim": "y", "applies": {"month": [7]}, "fetched_at": now}, ensure_ascii=False) + "\n",
    encoding="utf-8")
cand = Path(T, "候选.md")
cand.write_text(cand.read_text(encoding="utf-8") + "\n泉州 3 月不冷（F-001）；7 月台风（F-002）；开元寺免费（F-099）\n", encoding="utf-8")
FC = [sys.executable, str(d / "factcheck.py")]
out = run(T, ok=False, script=FC)
assert "F-099 不在事实库里" in out and "F-002" in out and "这一趟不能用" in out and "F-001" not in out, out
cand.write_text(cand.read_text(encoding="utf-8").replace("；7 月台风（F-002）；开元寺免费（F-099）", ""), encoding="utf-8")
run(T, script=FC)
# 编号挂错的数字、没编号的数字：列出来；改对之后通过
with open(fd / "事实.jsonl", "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"id": "F-003", "object": "泉州", "item": "门票", "claim": "开元寺门票 0 元", "quote": "开元寺免费开放，门票0元", "applies": {"month": [3]}, "fetched_at": now}, ensure_ascii=False) + "\n")
body = cand.read_text(encoding="utf-8")
cand.write_text(body + "开元寺门票 20 元（F-003）\n| 泉州 | 杭州高铁约 4.5h | 留下 |\n| 泉州 | 门票 | F-003 | 门票 0 元 |\n上限 ≤20km（本人-R1）\n", encoding="utf-8")
out = run(T, ok=False, script=FC)
assert "20 在 F-003" in out and "杭州高铁约 4.5h" in out and "门票 0 元 |" not in out and "≤20km" not in out, out
cand.write_text(body + "开元寺门票 0 元（F-003）\n| 泉州 | 杭州高铁（未核实） | 留下 |\n", encoding="utf-8")
run(T, script=FC)
# 国内：深挖不列签证 / 航班；池子提示用 regions.py 中国
import facts as FA2, flow as FL2
assert FA2.domestic(["国内"]) and FA2.domestic("福建") and not FA2.domestic(["日本"]) and not FA2.domestic(["出国"])
assert any("中国 --section Regions" in x for x in FL2.instructions(Path(T), {"step": "池子", "scope": "国内"}))
assert not any("regions.py 国内" in x for x in FL2.instructions(Path(T), {"step": "池子", "scope": "国内"}))
# 中文数字按阿拉伯数字对；停留时长不查；换成中文也躲不过「没出处」
with open(fd / "事实.jsonl", "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"id": "F-004", "object": "泉州", "item": "玩法", "claim": "西街全程游完大概需要一个半小时", "quote": "全程游完大概需要一个半小时", "applies": {"month": [3]}, "fetched_at": now}, ensure_ascii=False) + "\n")
cand.write_text(body + "1. **西街**（2 小时）：全程 1.5 小时（F-004）\n| 名称 | 时长 |\n|---|---|\n| 开元寺 | 1h |\n", encoding="utf-8")
run(T, script=FC)
cand.write_text(body + "从西街走到海边约十三公里\n", encoding="utf-8")
out = run(T, ok=False, script=FC)
assert "约十三公里" in out, out
cand.write_text(body, encoding="utf-8")
# 旅游攻略没有「方案确认」：排日后直接交付
assert "方案确认" not in FL2.FLOWS["旅游攻略"] and FL2.FLOWS["旅游攻略·继承"][-2:] == ["排日", "交付"]
# 核实：景点的事实记在上级地名下、原话提到它，也算已有
ctx2 = FA2.trip_ctx(Path(T))
lib2 = [{"id": "F-900", "object": "三清山", "item": "开放", "claim": "玉京峰需提前一天预约", "quote": "玉京峰需至少提前一天预约", "applies": {"month": ctx2["months"]}, "fetched_at": now}]
assert FA2.lookup(lib2, ctx2, "玉京峰", "开放", "三清山")[0] and not FA2.lookup(lib2, ctx2, "玉台", "开放", "三清山")[0]
assert not FA2.lookup(lib2, ctx2, "玉京峰", "开放")[0]
shutil.rmtree(ws)
PY9
echo

if [ "$fail" -eq 0 ]; then
  echo "通过：可以发布"
else
  echo "不通过：按上面提示改完再跑一次"
  exit 1
fi
