# 交付到飞书（可选）

> 下文 `<工具目录>` 指技能目录旁边的 `travel-tools`（`<技能目录>/../travel-tools`）；运行时写绝对路径。

飞书不是必需的。**没配置就交付本地本趟文件夹里的 .md**，功能一点不少。

## 配置：一个文件

所有配置写在**工作区**的 `travel-profile/feishu.local.md`（不进技能目录、不进发布包）：

```markdown
| 项 | 值 |
|---|---|
| profile | <lark-cli 的 profile 名> |
| brand | feishu 或 lark |
| 租户域 | <你的租户>.feishu.cn |
| 文件夹 | 旅行攻略 |
| 文件夹 token | <folder_token> |
```

下面的命令里 `<profile>` 一律替换成这个文件里的 profile 名。

## 先确认可用

```bash
lark-cli --profile=<profile> auth status 2>&1 | grep -q '"tokenStatus": "valid"' \
  && echo ready || echo not-ready
```

- `ready` → 可以写
- `not-ready` → 交付本地，并告诉用户："飞书没接，这次先给本地文件；想自动写需要装 lark-cli 并授权。"

不要在没配置时反复尝试写文档。

## 先分清是哪一类对象

| 链接长这样 | 对象 | 用哪套命令 |
|---|---|---|
| `.../docx/XXXX` | 用户新建的飞书文档 | `docs +fetch` / `docs +update` |
| `.../file/XXXX` | 云盘里的 .md 文件 | `markdown +fetch` / `+patch` |

`markdown +fetch` 读 docx 会返回 404——不是权限问题，是类型不对。

## 命令

### A. 用户自建文档（docx）——默认

```bash
# 读
lark-cli --profile=<profile> docs +fetch --doc "<链接或token>" --doc-format markdown

# 改一句
lark-cli --profile=<profile> docs +update --doc "<链接或token>" \
  --command str_replace --pattern "旧文本" --content "新文本" --doc-format markdown

# 所有产出先渲染再上传（候选文档 → 决策版；玩法清单/行程方案 → 去文件头和事实 ID）：不要直接上传本地文件
python3 <工具目录>/scripts/render_feishu.py <本趟文件夹>/候选.md --out <本趟文件夹>/候选-飞书.md
lark-cli --profile=<profile> docs +update --doc "<链接或token>" \
  --command overwrite --content @<本趟文件夹>/候选-飞书.md --doc-format markdown
# 决策版 = 结论/主题/候选/推荐/否决/微调需求单/待确认/确认记录 + 末尾一段海选摘要；
# 去掉文件头和事实 ID。完整海选表和事实出处只留在本地。不要手剪。

# 整篇覆盖（会丢掉未包含的富内容）
lark-cli --profile=<profile> docs +update --doc "<链接或token>" \
  --command overwrite --content @trips/xxx.md --doc-format markdown

# 末尾追加
lark-cli --profile=<profile> docs +update --doc "<链接或token>" \
  --command append --content @trips/xxx.md --doc-format markdown
```

整段替换用 `block_replace`（支持表格），前提是先 `docs +fetch --detail with-ids --scope outline` 拿 block id。

### B. 云盘 .md 文件

```bash
lark-cli --profile=<profile> markdown +create --name "xxx.md" --file trips/xxx.md \
  --folder-token <folder_token>
lark-cli --profile=<profile> markdown +fetch --file-token <token>
lark-cli --profile=<profile> markdown +patch --file-token <token> --pattern "旧" --content "新"
```

## 纪律

1. **先 fetch 再改。** 用户可能在飞书里动过，本地副本可能过期。
2. **小改 str_replace，大改 overwrite。** 改完再 fetch 一次确认。
3. **一趟旅行只对应一篇文档。** `trips/*.md` 的 front matter 记 `feishu_doc: <token>`，下次续写那篇，不要重开。
4. **给链接，也要给位置**：`云盘 → <文件夹> → 文档名`。
5. `high-risk-write`（删除、权限变更）先问，加 `--yes` 前必须得到确认。

## 已知限制

- **写 token 需要工作区外权限**（`~/Library/Application Support/lark-cli/`）。受限沙箱里 `auth login` 会报 `operation not permitted`，且授权已被消耗。重新授权要用全盘权限。
- `markdown` 与 `docs` 是两套 API，不要混用。
- `docs +update` 的 `overwrite` 和 `str_replace` 已实测通过；`--as bot` 创建的文档，CLI 会自动给用户开 full_access。
- **位置**：API 建的文件进「云盘」，不进「主页」。用户说"看不到"时，先让用户看云盘，而不是查权限。
- 宽表（>6 列）先拆两张，Drive 原生 Markdown 支持有限。
