# travel-tools

旅行规划技能包的共用部分，**不是一个单独触发的技能**（没有 SKILL.md）。各技能通过 `<技能目录>/../travel-tools/` 用它。

| 目录 | 是什么 |
|---|---|
| `scripts/` | fetch.py / facts.py（抓官方页面、共用事实库）、regions.py（海选池）、lp.py（LP 名单，可选；公开版不带）、routes.py（直飞清单）、filter.py（硬条件过滤）、days.py（按坐标分组）、poi_search.py、profile.py、render_feishu.py、check_links.py；flow.py（步骤提醒、记确认点的选择）；factcheck.py（交付前事实对账）；md.py（读 Markdown 的小工具） |
| `data/` | 内置名录（联合国 M49 国家表、省级表、枢纽机场、官方域名…），来源见 `data/README.md` |
| `references/` | 几个技能都要用的说明书：brief（需求单）、delegation（派核查子 agent）、research、sources（数据源白名单）、output-format、group-planning、feishu |

安装时这个目录要和各技能目录放在同一层（软链接也一样）。
