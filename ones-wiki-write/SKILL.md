---
name: ones-wiki-write
description: 往 ONES Wiki 的新版协同编辑器页面写入内容时使用——页面详情里 ref_type=6、带 ref_uuid 的那类页面（ones skill 里写成「无法通过 API 写入」）。场景：给 wiki 页里的表格加行、插图、改文字、补全页面内容；用户给出 wiki 链接或 page uuid 让你改页面。只读页面内容、旧版页面（ref_type 不是 6）不用本 skill。
---

# ONES 协同编辑器 Wiki 页代写

新版协同编辑器页没有写正文的 REST，但编辑器自己走 ShareDB over WebSocket，照它的协议提交 op 就能代写。做法固定四步：**取快照 → 离线造 op 并用编辑器自己的 json1 实现回放核对 → 提交 → 重新取快照比对**。服务地址、令牌、握手、op 格式脚本和 [references/protocol.md](references/protocol.md) 里都有，不需要抓包，也不需要读前端代码。

## 需要的输入

1. **页面**：wiki 链接里的 page uuid（`…/space/{space}/page/{page}`）。文档 id 脚本会自己从页面详情取。
2. **凭据**：`~/.xyinfpilot/.env` 里的 `ONES_TOKEN`、`ONES_USER_UUID`。缺了按 ones skill 的 Preflight 向用户要。
3. **写什么、写在哪**：见「写之前先问」。

## 处理流程

`$SKILL` 指本 skill 的目录（加载时给出的 base directory）。**每条命令前都要 `source` 一次环境**，shell 变量不跨命令保留。

```bash
SKILL=~/.claude/skills/ones-wiki-write
source $SKILL/scripts/ones_env.sh <page_uuid> '' <数据目录>      # 后两个参数可省略：文档 id 自动取，数据目录默认 /tmp/ones-wiki-<page_uuid>
```

### 0. 自检（第一次用才跑）

拿到本 skill 第一次用、改过 `scripts/`、重新下载前端包之后，造 op 之前先跑一遍。全部离线，共约 3 分钟：

```bash
python3 -I -B $SKILL/scripts/selfcheck.py && python3 -I -B $SKILL/scripts/selfcheck_send.py
```

### 1. 取快照（只读）

```bash
python3 -I -B $SKILL/scripts/wiki_fetch.py                       # 打印 version 和根块一览；快照存 <数据目录>/snap.view.json
python3 -I -B $SKILL/scripts/tgrid.py <数据目录>/snap.view.json <表下标> 20     # 表格按行列打成文本；20 是每格最多字符数
python3 -I -B $SKILL/scripts/wiki_fetch.py --published              # 读者现在看到的（已发布）内容；打印它与快照不同的键
python3 -I -B $SKILL/scripts/wiki_fetch.py --image <图片前缀>        # 下载一张图片到数据目录、打印路径，再用 Read 工具看
```

`<图片前缀>` 是 tgrid 输出里 `<img:` 后面那 12 位。缩略图上常有坐标格里没有的信息（比如窗口编号），判断「原来的顺序」之前先看图。

### 2. 造 op（离线）

- **给表格加行**：不插图的几行，照 protocol.md「表格加行」里那个完整的小脚本；行多、要插图的，照 [examples/add_table_rows.py](examples/add_table_rows.py) 的结构写（要插图先用 `wiki_upload.py` 上传，拿资源 id）。
- **其他改动**（改文字、往格里加块、格内块重排、加段落、换图）：按 protocol.md 的「op 速查」写。速查里没有的，用 `wiki_history.py` 加 `opp.py` 找编辑器自己写同类改动的历史 op，照着写。
- 每个都配一份**预期文档**，攒齐后**一次** `jsonops.validate`（通过时打印「离线校验通过」），再用 `jsonops.save_plan` 写成 `plan.json`。

**提交前自己看一眼结果**：

```bash
python3 -I -B $SKILL/scripts/tgrid.py <plan.json> <表下标> 20     # 全部 op 生效之后的表格
```

对照用户的话检查落点和内容。校验只证明「op 的效果等于你的预期」，不证明「你的预期等于用户要的」。改的是格子里的多行文字时，把最后的数字调大（比如 200），否则改前改后看起来一个样。

### 3. 提交

```bash
python3 -I -B $SKILL/scripts/wiki_send.py <plan.json>              # 中断后接着提交：--skip <已生效的个数>
```

脚本会先离线回放 plan、核对线上版本等于基准，再逐条提交等 ack，最后重新取快照与预期逐键比对。它停下来时就按「错误处理」里的提示处理，不要绕过它自己发消息。

### 4. 收尾

告诉用户三件事：写了什么（版本从几到几；表格改动贴出改动前后的那几行）；**没有发布**，请在编辑器里检查后点发布；要撤销，用编辑器的历史版本。

## 写之前先问

动笔前用一句话向用户复述「写什么、写在哪、什么顺序」。用户的话有**两种以上读法**时——「顺序不改」「保持原样」「按原来的」这类指代，可以指文档现状，也可以指代码现状——把每种读法各会写成什么列出来，问清再写。没歧义的直接做。

| 借口 | 现实 |
|---|---|
| 「大概率是这个意思，先写上，不对再改」 | 2026-12-02「6x2、8x1 的填充顺序不做修改」有两种读法。没问就写，来回三轮才纠正，差点把已经写对的改掉。 |
| 「只是一行，离线校验省了」 | json1 的合法性检查拦不住写坏结构的 op（格子串位、把数组插成一个元素）。这两种写坏的 op 都是靠回放加网格核对抓住的。 |
| 「页面反正是我在改，发布也顺手做了」 | 发布后所有读者立刻看到。发布接口本 skill 没有验证过，脚本也不提供；用户明确要求代发布时同样不做，告诉用户在编辑器里点一下发布就行。 |

**看到这些就停**：心里在写「大概率 / 应该是 / 差不多是这个意思」；想提交没经过 `jsonops.validate` 的 op；想改 `v`、跳过版本核对，或绕开 `wiki_send.py` 直接发消息；想调发布接口——用户明确要求代发布、说责任他担，也不调。

## 错误处理

| 现象 | 处理 |
|---|---|
| `缺少 ONES_PAGE` / `MISSING ONES CREDENTIALS` | 没先 `source ones_env.sh`，或 `~/.xyinfpilot/.env` 里没有凭据（按 ones skill 的 Preflight 向用户要）。 |
| `这个页面不是协同编辑器页（ref_type=…）` | 旧版页面，改用 ones skill 的草稿三步流程。 |
| `页面令牌已失效，重新申请` | 正常现象，令牌约 2 小时过期，脚本自己续。续了仍被拒，检查 `ONES_TOKEN`。 |
| `403 Client Error: Forbidden for url: …/versions` 或 `…/resources` | 自己写请求读 REST 时查看令牌过期了。这是过期，不是权限不够：先 `wiki_common.fetch_token("view")` 再读；走 `view_get` / `fetch_image` 会自己续。 |
| `线上文档（vN）与「基准 …」不一致` | 取快照之后页面被别人改过。重新取快照、重新造 plan。 |
| `中止：…收到别人的 op` | 有人正在编辑器里改这一页。先问用户，别硬写。 |
| `中止：…等回应超时` | 先看提示里的线上版本，分清是没写进去，还是写进去了但没等到 ack，再决定是否用 `--skip` 续传。 |
| `回放结果与预期不一致` / `check_insert` 断言 | op 写错了。按 protocol.md「json1 op 要点」改对再提交。 |
| `找不到前端包` | `bundle/` 缺失，按 protocol.md「前端包」重新下载。 |

## 注意事项

- 令牌只经脚本使用。不要 `cat` 数据目录里的 `token.*.json`；看响应先打码（`wiki_common.mask`）再截断。
- 每调一次 node 约 4~6 秒（要加载 15MB 前端包），校验要攒成一次做。
- 始终用中文与用户交互。
