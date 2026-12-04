# 名录数据（data/）

这些文件只回答"有哪些地方"，不回答好不好、开不开、多少钱。

| 文件 | 内容 | 从哪来 | 可信度 |
|---|---|---|---|
| `world.tsv` | 247 个国家/地区，按 6 个大洲分 | 联合国统计司 M49 官方表，`scripts/build_data.py world` 生成，文件头写着 URL 和读取日期 | 官方 |
| `aliases.tsv` | 常用写法 → M49 条目（越南/Vietnam/Viet Nam） | 维护者整理 | 只用于匹配名字，不是事实 |
| `china.tsv` 的 34 个省级行政区 | 省级名单 | 国家行政区划（34 个省级行政区） | 稳定事实 |
| `china.tsv` 的市/县/片区 | 237 条 | 模型整理（v1，2026-11-30） | **未核实**，只在联网失败时兜底 |
| `japan.tsv` | 84 条 | 模型整理（v1，2026-11-30） | **未核实**，只在联网失败时兜底 |
| `wv-filter.tsv` | Wikivoyage 链接过滤名单 | 维护者整理 | — |
| `official-domains.tsv` | `fetch.py` 的域名规则：官方放行 / 攻略类（guide，只能记预算估算）/ 代理、存档、百科、社区、OTA 拒绝 | 维护者整理 | — |
| `hubs.tsv` | `routes.py` 要查的出发枢纽：10 个国际 + 14 个区域航空枢纽，每行附规划原文、抓取器和探测结果 | 《"十四五"民用航空发展规划》（gov.cn PDF，2026-12-01 读取） | 官方（名单）；官网域名和抓取器状态是维护者探测结果 |
| `intl-stations.tsv` | 时刻表站名 → 国家 → 时区（含"国内""不计"标记） | 维护者整理 | 只用于匹配，不是事实；routes.py 会列出认不出的站名 |

城市和片区这一层，正常情况下由 `regions.py` 联网从 Wikivoyage 读（带过滤），池子里每条都标着页面、章节和读取日期。

## 为什么是这样分

2026-11-30 复盘发现两件事：

1. 上一版 `china.tsv` / `japan.tsv` / `world.tsv` 是模型一次写出来的，README 里写的"依据民政部、文旅部"并没有真的去读。名录本身就是记忆。
2. 上一版把 Wikivoyage 整个删掉的原因，是模型服务商的**内容审查拒答**：未过滤的中国页面链接清单里有争议地区，模型读到后拒绝继续。这不是数据安全问题。

所以现在：

- **国家层**换成了能追溯的官方表（M49）。
- **城市层**恢复 Wikivoyage，但只经过 `regions.py`：只留目的地类页面，丢掉 `wv-filter.tsv` 里的条目，丢掉的不打印。
- 模型整理的两份表降级为兜底，用到时池子里会标"内置名录 v1（未核实）"。

## 没做到的

- 国家历史文化名城、5A 景区、世界遗产没有接官方名单：住建部网站从这里连不上，UNESCO 名录接口拒绝脚本访问（403）。需要时请人工下载官方名单放进来，并在下面记一行。
- `china.tsv` 的省级名单没有联网复核（民政部网站从这里连不上）；34 个省级行政区是稳定事实，风险低。

## 过期与更新

| 数据 | 过期 | 怎么更新 |
|---|---|---|
| M49 | 180 天 | `python3 scripts/build_data.py world` |
| Wikivoyage 清单 | 30 天 | 按池子"生成记录"里的命令重跑 |
| 直飞清单 | 一个航季（3 月底 / 10 月底换季） | `python3 scripts/routes.py build --out <工作区>/trips/直飞-<航季>.tsv` |
| 缓存 | 1 天 | 自动；目录见 `regions.py --data` |

改任何一个文件，在下面记一行。

| 版本 | 日期 | 改了什么 |
|---|---|---|
| v1 | 2026-11-30 | 移除 Wikivoyage，改建内置名录（模型整理） |
| v2 | 2026-11-30 | `world.tsv` 改由 UN M49 生成；新增 `aliases.tsv`、`wv-filter.tsv`；恢复 Wikivoyage（带过滤）作为城市层主来源；`china.tsv`/`japan.tsv` 降为兜底并标未核实；南靖英文名改为 Nanjing County |
| v3 | 2026-12-01 | 新增 `official-domains.tsv`（fetch.py 域名规则） |
| v5 | 2026-12-02 | `hubs.tsv` 按逐个机场的探测结果重写备注；新增深圳、青岛、成都双流三个实时动态抓取器；更正沈阳（原记的域名是待售页）、拉萨（原记的域名已过期）为未核实；`intl-stations.tsv` 补 325 条；`official-domains.tsv` 加 szairport.com、qdairport.com、cdairport.com |
| v4 | 2026-12-01 | 新增 `hubs.tsv`（24 城、26 个机场；只有杭州萧山有抓取器，其余标未核实）、`intl-stations.tsv`；`official-domains.tsv` 加类型 guide 和 lonelyplanet.com |
| v6 | 2026-12-01 | `official-domains.tsv`：lonelyplanet.com 的说明加上「推荐名单只走 lp.py」（类型仍是 guide，fetch.py read 仍拒绝） |
