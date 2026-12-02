# ONES 协同编辑器协议参考

配合 SKILL.md 使用。每条都标了验证程度：**实测** = 2026-12-02 在真实页面上跑通；**离线** = 用编辑器自己的 json1 实现（`bundle/`）回放验证过，没在真实页面提交；**观察** = 从编辑器自己的历史 op 里看到的写法。ONES 升级后协议可能变，先跑只读的 `wiki_fetch.py` 确认握手和订阅还通。

## 地址与令牌

| 项 | 值 |
|---|---|
| 编辑器基址 `DOC` | `https://nones.xylink.com/wiki/api/wiki/editor/{team}/{ref_uuid}`；WebSocket 把 http 换成 ws，带 `Origin` 头 |
| 页面详情 | `GET /wiki/api/wiki/team/{team}/page/{page}`（带 space 的路由也行）→ `ref_type: 6`、`ref_uuid` |
| 页面令牌 | `GET /wiki/api/wiki/team/{team}/online_page/{page}/token?action=edit\|view` → `{token}`，97 字符，约 2 小时过期 |
| ONES 接口头 | `ones-auth-token`、`ones-user-id`（值在 `~/.xyinfpilot/.env`） |
| 编辑器 REST 头 | `x-live-editor-token: <页面令牌>`、`x-live-editor-base-url: base64url(DOC)`（去掉填充的 `=`） |

令牌过期（实测约 2 小时）后，握手回 `{"err":1001,"msg":"user auth error","name":"AuthError"}`，**REST 回 403**（`{"message":"Forbidden resource"…}`）。REST 的 403 是令牌过期，不是权限不够，重新 GET 一次即可。查看、编辑两个令牌各自过期，互不影响；读历史版本、读图，两种令牌都行（实测）。脚本里读 REST 走 `wiki_common.view_get` / `fetch_image`，遇到 403 会自己重新申请查看令牌。

## WebSocket 消息

连上后服务端先推 `{"a":"init",…}`，不用回。

| 动作 | 发送 | 收到 |
|---|---|---|
| 握手 | `{"a":"hs","id":<clientId>,"auth":{"appId":team,"docId":ref,"userId":…,"permission":"w"或"r","token":…,"displayName":…,"avatarUrl":""},"options":{"ping":{"interval":50000,"timeout":150000}}}` | `{"a":"hs"}` |
| 取快照 | `{"a":"f","c":team,"d":ref,"v":null}` | `{"a":"f","data":{"v":<版本>,"data":<文档>,"type":"http://sharejs.org/types/JSONv1"}}` |
| 订阅 | `{"a":"s","c":team,"d":ref,"v":null}` | 同上；之后别人提交的 op 会推过来（`src` 是对方的 clientId） |
| 提交 | `{"a":"op","c":team,"d":ref,"v":<文档版本>,"src":<clientId>,"seq":<从 1 递增>,"x":{},"op":[…]}` | `{"a":"op","c","d","v":<同一个 v>,"src","seq"}`，生效后版本 = v+1 |

`clientId` 是一个字母加 8 位随机串。除握手外，消息里不能带 `id` 字段。`v` 过期时提交会失败，所以提交前先订阅核对版本。

## 文档模型

```
{blocks: [根块…], <格id>: [块…], meta, authors, comments, commentators}
```

- 根块：`text`（可带 `heading`）、`list`（`ordered`、`level`、`groupId`）、`table`。`meta`、`authors` 由服务端维护，离线回放不出来，比对时要排除。
- 文本块：`{"id","type":"text","text":[{"insert":"…"}]}`，`text` 是 quill Delta。
- 表格块：`children`（格 id 的顺序列表）、`rows`、`cols`、`colsWidth`、若干 `"<格id>_rowSpan"` / `"_colSpan"`。格的内容放在文档顶层的 `<格id>` 键下。**被合并盖住的格不在 `children` 里**，渲染时按「下一个空位」依次放（`tgrid.Grid` 如实还原）。
- id：首字符字母 + 8 位随机（字母、数字、下划线），不能与文档里已有的重复（`jsonops.used_ids`）。

## json1 op 要点

- 单个下降直接写：`["blocks", 5, "children", {…}]`。多个下降才各用 `[]` 包起来放进一个列表：`[["格id", {…}], ["blocks", 5, ["children", {…}], ["rows", {…}]]]`。同一容器的兄弟键按码点升序（大写 < `_` < 小写）。
- 写**已有**的键必须 `{"i": 新值, "r": true}`；**不存在**的键只能 `{"i": 值}`。
- **往列表里插入，`i` 的值就是要插入的那个元素本身**：`{"i": 块}`。写成 `{"i": [块]}` 会把数组整个当成一个元素插进去。
- `checkValidOp` 通过不代表能 `apply`（上面两种错误它都拦不住，回放才暴露）。所以每个 op 都要回放，并和预期文档比。
- 比较文档要顺序无关（Python 里 `dict == dict` 即可；JS 的 `isDeepStrictEqual` 对键顺序敏感，不能用）。

## op 速查

| 改动 | op | 验证程度 |
|---|---|---|
| 表格加一行 | 用 `table_rows.insert_row` | 实测（17 次） |
| 改一段文字（整段替换，可求逆） | `["blocks", <块下标>, "text", {"i": [{"insert": "新文字"}], "r": true}]`；格内块把前两项换成 `"<格id>", <块下标>` | 离线 |
| 往格里加一个块、插一张图 | `["<格id>", <块下标>, {"i": 块}]` | 观察 + 离线 |
| 表格后加一段 | `["blocks", <下标>, {"i": 块}]`（下标 = 现有根块数，即加在末尾） | 离线 |
| 整格内容替换；格内块重排（块对象原样、只换顺序） | `["<格id>", {"i": [块…], "r": true}]` | 离线 |
| 换图片数据 | `["<格id>", <块下标>, "embedData", {"i": {…}, "r": true}]` | 观察 + 离线 |
| 改文字（局部编辑，**不能求逆**） | `["<格id>", <块下标>, "text", {"et": "rich-text", "e": [{"retain": 3}, {"insert": "…"}]}]` | 观察 |

速查里没有的改动：`python3 -I -B $SKILL/scripts/wiki_history.py` 拉历史 op，`python3 -I -B $SKILL/scripts/opp.py <数据目录>/ops.all.json <版本号>…` 打印编辑器自己是怎么写的，照结构写，回放验证。

## 表格加行

`table_rows.insert_row(doc, 表下标, at_row, cells, group=None)`，`cells` 是 `{列号: [块…]}`。不插图的几行，一个完整的小脚本就够（放在数据目录里跑，先 `source` 环境）：

```python
"""给表格加一行。用法：python3 -I -B add_one_row.py <快照 json> <plan.json>"""
import json, os, sys
sys.path.insert(0, os.path.expanduser("~/.claude/skills/ones-wiki-write/scripts"))     # 本 skill 的 scripts 目录
import jsonops, table_rows

snap = json.load(open(sys.argv[1]))
doc, T = snap["data"], 5                                   # T：表格在根块里的下标，看 wiki_fetch.py 打印的根块一览
hits = table_rows.find_rows(doc, T, 1, "4x3")              # 第 1 列（标识）里的哪一行
assert len(hits) == 1, hits                                # 标识必须唯一
gid = table_rows.group_cell(doc, T, hits[0])               # 这一行首列所属的合并组；不是合并组就是 None
used = jsonops.used_ids(doc)                               # 新块、新格的 id 不能与文档里已有的重复
cells = {k: [jsonops.text_block(used)] for k in range(1, doc["blocks"][T]["cols"])}     # 列号: 这一格里的块。每一列都要给，留空的放一个空文本块
cells[1] = [jsonops.text_block(used, "4x4")]
cells[3] = [jsonops.text_block(used, "[0, 0, 1, 1]")]
op, new, info = table_rows.insert_row(doc, T, hits[0] + 1, cells, group=gid, used=used)   # 落在那一行之后；首列并入了组，不用给
table_rows.check_insert(doc, new, T, info)                 # 新表格 = 旧表格插一行、其余逐格不变
jsonops.save_plan(sys.argv[2], os.environ["ONES_PAGE"], snap,
                  [{"summary": "4x4：并入「4画面」组、4x3 之后", "op": op,
                    "inverse": jsonops.validate(doc, [(op, new)])[0]}], new)
```

另起一行不并入组：不传 `group`，`cells` 给满第 0 列起的每一列（第 0 列就是这一行首列的格）。行多、要插图的看 [examples/add_table_rows.py](../examples/add_table_rows.py)。op 的样子与编辑器自己加行一致：

```
[["<新格id>", {"i": [块…]}], …
 ["blocks", <表下标>, ["children", {"i": <全量新列表>, "r": true}],
                     ["rows", {"i": <行数+1>, "r": true}],
                     ["<组格id>_rowSpan", {"i": <原值+1>, "r": true}]]]
```

难点是新格在 `children` 里插的位置，位置错了格子会串位：

| 落点 | 新格插在哪 | 新行的首列 |
|---|---|---|
| 并入首列合并组，落在组内（含组的最上面） | 落点行里第 1 列起最靠前的格之前 | 组格（落在组最上面时，组格的锚点上移到新行） |
| 并入首列合并组，落在组的下一行 | 落点行里最靠前的格之前（否则那一行自己的首列格会被挤进新行） | 被组格盖住 |
| 另起一行（不并入组） | 落点行最靠前的格之前；`at_row` = 行数时加在末尾 | `cells` 里给的第 0 列 |

只支持首列的纵向合并组。每种情形都由 `check_insert` 核对「新表格 = 旧表格插一行、其余逐格不变」，`selfcheck.py` 里都有用例。

## 图片

1. 上传：`python3 -I -B $SKILL/scripts/wiki_upload.py <结果 json> <图片>… [--dry-run]`。资源 id = `base64url(sha256(文件))` + `.png`。先 `POST {DOC}/resources/{hash}`（JSON `{name, size}`）查重——已存在直接回 `["<id>"]`，这一步不创建资源；不存在再 `POST {DOC}/resources`（multipart：`file-size`、`file-hash`、`file`）。只实测过 PNG。
2. 图片块（`jsonops.image_block`）：

```json
{"id": "…", "type": "embed", "embedType": "image", "align": "left",
 "embedData": {"src": "<资源 id>", "widthPercent": 22.539370078740156, "<md5(src)>_width": 229, "<md5(src)>_height": 138, "0_flex": 1}}
```

`widthPercent = 像素宽 / 1016 * 100`（这个算式的结果与编辑器写的逐位相同）。页面上缩略图格的惯例是图片块后面跟一个空文本块。
3. 读图：`python3 -I -B $SKILL/scripts/wiki_fetch.py --image <图片前缀>` 把图片下载到数据目录并打印路径（实测 PNG），再用 Read 工具看。底层是 `wiki_common.fetch_image`：`GET {DOC}/resources/{encodeURIComponent(资源 id)}`，带查看令牌的两个头。缩略图上常有坐标格里没有的信息（比如窗口编号），判断「原来的顺序」之前先看图。

## 版本、发布、历史

- `GET {DOC}/versions`：发布里程碑列表（`wiki_common.view_get("/versions")`）。其中的 `version` 是里程碑 id（毫秒时间戳），不是文档的 v 号。`POST {DOC}/versions {publish, tag}` 是发布，**本 skill 不调**。
- `GET {DOC}/versions/latest`：当前文档，含未发布改动。
- 已发布内容：`python3 -I -B $SKILL/scripts/wiki_fetch.py --published`（底层 `wiki_common.rest_content()`），阅读视图渲染用的那一份。存成 `<数据目录>/published.json`，并打印它与快照不同的键（`jsonops.diff_docs`，排除 `authors`、`meta`）。0 个就是没有未发布改动，读者看到的和快照一样。
- `GET {DOC}/versions/before/{里程碑id}?withOp=true&from={里程碑id}`：历史 op（`ops`，按 `v`）。**返回范围不稳定**：未发布区间的 op 读不到；2026-12-02 页面发布后，之前能读的 v1189–v1385 就不再返回了。只当写法的参考，不要拿它做回滚或校验。
- 回滚：`plan.json` 里每个 op 都带逆 op（改了富文本的除外），倒序作用即回到基准（17 个逆 op 回归验证过）；实际操作用编辑器的历史版本更直接。

## 前端包

`bundle/`（约 15MB：`index.*.js`、`lib.*.js`、`chunks/334.js`）是 ONES 编辑器页的前端代码，离线校验用的 json1 实现（模块 `aNVa`，文本子类型 `rich-text`）从这里加载。**`bundle/` 不进 git**（`.gitignore` 里排除了），新克隆的仓库里没有它：第一次用之前按下面步骤拿一次，脚本报 `找不到前端包` 也回到这里。ONES 升级后它会过期，同样重拿（实测，不用登录）：

1. `GET https://nones.xylink.com/wiki/` 得到 index.html，里面列了 `scripts/runtime.<hash>.js`、`scripts/lib.<hash>.js`、`scripts/index.<hash>.js`。脚本都在 `https://nones.xylink.com/wiki/scripts/` 下：`lib`、`index` 下载到 `bundle/`，文件名不变。
2. 含 json1 的分片也在这个目录，文件名带内容哈希：`scripts/<编号>.<8 位哈希>.js`，哈希查 `runtime.<hash>.js` 里分片文件名函数末尾那张表（`…"."+{…334:"a5a61907",…}[e]+".js"`）。现在是 `https://nones.xylink.com/wiki/scripts/334.a5a61907.js`，下载后放进 `bundle/chunks/`。ONES 升级后编号、哈希都会变：从表里按编号逐个下载，搜 `aNVa:function`。
3. `runtime.*.js` 不要放进 `bundle/`（它会去拉入口脚本）。
4. 重跑 `selfcheck.py`。index.html 里列的 `lib`、`index` 文件名与 `bundle/` 里的一致，就说明没过期。
