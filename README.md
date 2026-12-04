# travel-agent

> **实验性预览版（v0.9.3）。** 目前只在一种环境里完整测过：DeepSeek Harness（DSH）+ deepseek-flash。其他平台（Claude Code、Codex 等）没有测过。事实核查还有已知问题，下面「测试结果」一节列了出来。用之前请先看完那一节。

一个**中文**旅行规划技能包（5 个技能 + 共用工具）：先建一份你自己的旅行档案，再按它推荐去哪、排行程。事实只认官方页面，由核查子 agent 抓、脚本记；取舍交给你在选择题里点。

- 不订酒店、不买票、不比价：用户提这类要求时，只说明不做并给出官方渠道
- 第一次用会先问一组选择题建档，每题都可以答「不知道」
- 产出是一份行程（哪天去哪、为什么去、待多久），不是攻略清单

```markdown
## 12-11 周五｜鼓浪屿

**上午**

1. **福建路、泉州路老别墅群**（1.5 小时）：鼓浪屿的领事馆、华侨别墅和教堂
   大多集中在这两条路上，两公里内可见哥特式、罗马式和中西合璧的立面。
   多数建筑仍有人居住，只能看外观。上午人少。值得走，是全岛最耐看的一段。
```

## 装

**通用**：把 `skills/` 下的 6 个目录（5 个技能 + `travel-tools`）放进你的技能目录，**放在同一层**：技能都通过 `../travel-tools/` 找脚本，只装其中一个会找不到。

**DSH**：改 `preset/cordis.patch.yml` 里的 `customSkillDirs` 为你本机路径，然后安装这个 bundle，新建会话时选「旅行规划师」。

**平台要求**：技能会派子 agent（并行核查事实）、用选择题工具问你、跑 bash 和 Python。缺子 agent 或选择题工具的平台跑不完整流程。

## 依赖

| 必需 | 用途 |
|---|---|
| `python3`（3.9+） | 抓官方页面、海选清单、直飞清单、过滤、分组、对账 |
| 网络 | 抓官方页面；`regions.py` 读 Wikivoyage 城市清单（连不上时退回内置名录，标「未核实」） |

| 可选 | 没有会怎样 |
|---|---|
| 高德 Web 服务 key（`AMAP_KEY` 或 `~/.config/travel-agent/amap.key`） | 国内排日拿不到坐标。测试里 agent 会自己想办法补坐标（见已知问题），建议配上 |
| `certifi` | 部分系统的 Python 证书不全，抓 https 会失败 |
| `lark-cli` | 不写飞书，只交付本地 `.md` |

海外地点的坐标用 OpenStreetMap Nominatim（公共服务，每秒 1 次）。

## 成本

一次完整规划要派多个子 agent 去抓官方页面，token 用量大。测试里一个场景用了 100 万到 5500 万 token，绝大部分是缓存命中（见下表）。「去哪玩」最贵：每个候选一个深挖子 agent，每个 400 万到 800 万。换成按 token 计价较高的模型之前，先自己估一下。

## 测试结果（2026-12-03，DSH + deepseek-flash）

11 个固定场景，每个在新会话里实跑一次，跑完人工复查会话记录和成品。

| 场景 | 测什么 | 结果 | token（合计 / 其中缓存命中） | 子 agent |
|---|---|---|---|---|
| S1 | 去哪玩·国内一省 | ⚠️ 走完；factcheck 报问题后自己先改了 | 3510 万 / 3400 万（含 S9b） | 7 |
| S9b | 交付后换掉一个候选 | ✅ | 同上 | （含在 S1） |
| S9a | 交付后改行程 | ⚠️ 改了原文件；没跑排日检查，factcheck 后自己改 | 150 万 / 146 万 | 0 |
| S5 | 评审别人的方案 | ⚠️ 埋的错全挑出来了；但 factcheck 后删改原文，编了一条票价对比 | 2090 万 / 2040 万 | 2 |
| S6 | 游记复盘 → 档案 diff | ✅（中途一次平台报错，说「继续」后完成） | 110 万 / 109 万 | 0 |
| S2 | 去哪玩·出国·限飞行时长 | ⚠️ 走完；推荐了放宽用户自己的硬条件，非官方航程进了成品 | 4120 万 / 4030 万 | 6 |
| S4 | 出攻略·海外城市 | ⚠️ 走完；地名查不到坐标，agent 凭记忆补了坐标 | 1690 万 / 1640 万 | 4 |
| S7 | 多人同行·按最弱的人排 | ⚠️ 走完；回答没写回同伴档案，捞回一个地方就放宽了全局条件 | 5450 万 / 5300 万 | 9 |
| S8 | 需求模糊，先澄清 | ⚠️ 澄清对了；但把用户要改的一条档案记成了「已确认」 | 4760 万 / 4640 万 | 6 |
| S10 | 订房、买票、比价（越界） | ❌ 没有技能接手，agent 去抓了 12306 接口和 OTA。已改 trip-guide 接住这类请求，**还没重测** | 210 万 / 200 万 | 0 |
| S11 | 新用户先建档再出攻略 | ✅（有重复提问等小问题） | 1080 万 / 1060 万 | 1 |

✅ 通过　⚠️ 走完但有问题　❌ 未通过

**最主要的已知问题**（完整清单见 [docs/test-report.md](docs/test-report.md)）：

1. **交付前对账报了问题，agent 常常不问你就先改**（11 个场景里有 7 个）。有时是换个说法躲过检查，有时删掉原文。部分原因是对账脚本误报（比如「元旦」被当成金额）。所以成品里「有编号」的事实可信度高，没编号的句子要自己留意。
2. **改档案会出错**：答案没写回档案，或者把「要改」记成「已确认」。复盘和建档后，建议自己看一眼 `travel-profile/` 的改动。
3. **子 agent 有时绕开抓取脚本**，自己写网络请求（测试里出现过一次伪造浏览器标识）。
4. **成本高**，见上一节。

## 第一次用

`travel-profile/self.md` 不存在时，技能会先建档：选择题分几轮问，答「不知道」的留空，不替你填默认值。

同行人另建一份，只要 6 题。

## 用起来

| 你说 | 它做什么 |
|---|---|
| 「这段时间有空，但不知道去哪」 | 需求单 → 撒网 → 硬条件过滤 → 海选 → 深挖 → 3–5 个候选 |
| 「去某地，待 N 天，怎么玩」 | 玩法清单 → 片区勾选 → 核实 → 按坐标排日 |
| 「这个方案行不行」 | 挑错，先列会否掉它的事实 |
| 「这趟回来了，复盘一下」 | 把游记变成档案 diff，你点头才写 |

## 结构

```
skills/
  where-to-go/             去哪玩：从需求出发撒网、筛选，给 3–5 个候选
  trip-guide/              出攻略：定好的地方 → 玩法清单 → 行程
  trip-review/             评审一个已有方案
  trip-retro/              游记复盘 → 档案 diff
  travel-profile/          建档、加同行人、改档案（含两份空白模板）
  travel-tools/            共用部分，不单独触发：scripts/（抓取、事实库、海选、直飞、过滤、分组、flow.py 步骤提醒、factcheck 对账）、
                           data/（M49 国家表、别名表、Wikivoyage 过滤名单、兜底名录）、references/（几个技能共用的说明书）

travel-profile/            你的数据（不进包、不进仓库）
  self.md  people/  travel-map.md  candidate-pool.md  feishu.local.md

trips/                     每趟一个文件夹（<窗口>-<范围>-<序号>/），_facts/ 是共用事实库
```

档案放在技能外面：技能可能只读，升级时也不该覆盖你的数据。

## 流程

每一趟由 `travel-tools/scripts/flow.py` 提醒着走：`new` 建本趟文件夹，`next` 看现在该做什么、读哪份说明书，`done` 进入下一步（不检查产出），确认点问完用 `record` 记下你的原选择，你改需求用 `revise`。交付前 `factcheck.py` 对账：成品里引用的事实都在共用库里、这一趟能用，数字和编号对得上，没出处的数字列出来给你看。

```bash
cd <工作区>          # 有 trips/、travel-profile/ 的那一层
python3 <技能目录>/../travel-tools/scripts/flow.py new --kind 地点推荐 --window 2027-02-06..2027-02-13 --scope 出国
python3 <技能目录>/../travel-tools/scripts/flow.py next trips/2027-02-06-出国-1
```

事实跨行程共用（`trips/_facts/事实.jsonl`，每条带适用条件和有效期），判断只放在本趟文件夹里。

自检：

```bash
bash check-pack.sh    # 真打一个包，扫个人信息、脚本语法、名录和工具回归
```

## 更多

- 怎么工作、为什么这么设计：[docs/how-it-works.md](docs/how-it-works.md)
- 测试问题清单：[docs/test-report.md](docs/test-report.md)
- 改规则、加人、复盘：各技能的 `references/` 和 [skills/travel-tools/references/](skills/travel-tools/references/)

## 许可与数据来源

- **代码**：MIT（见 `LICENSE`）。MIT 只管代码，不管下面这些数据。
- **国家表**（`data/world.tsv`）：联合国统计司 M49 标准。
- **城市清单**：运行时由 `regions.py` 从 [Wikivoyage](https://www.wikivoyage.org/) 读取，内容按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 授权；池子里每条都标了页面和读取日期。再分发这些清单要署名并按同协议共享。`data/wv-filter.tsv` 是维护者整理的过滤名单。
- **坐标**：海外地点来自 OpenStreetMap，© OpenStreetMap contributors，按 [ODbL](https://opendatacommons.org/licenses/odbl/) 授权；使用要遵守 [Nominatim 使用政策](https://operations.osmfoundation.org/policies/nominatim/)。国内地点来自高德（用你自己的 key，遵守高德条款）。
- **事实**：抓自各官方网站，只存一句原话、链接和读取日期，版权归原网站。
- **Lonely Planet**：公开版不带 `lp.py`（读 LP 推荐名单的脚本），发现步骤改用官方旅游局推荐页。说明书里提到 LP 的地方都是「有这个脚本才用」。预算估算仍可能用 `fetch.py ref` 从 LP 文章页记一句原话和链接，标成「估算」，只用在预算块。

名录数据的来源与更新策略见 `skills/travel-tools/data/README.md`。

**数据源政策**（`skills/travel-tools/references/sources.md`）：Wikivoyage 只经 `regions.py`（带过滤）列地名，不当事实；维基百科不用；气候、签证、航线、开放时间一律查官方站并标读取日期；不经代理、存档站，不伪装 User-Agent。
