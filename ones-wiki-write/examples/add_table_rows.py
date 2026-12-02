"""示例：给一页 wiki 里的表格补行（真实场景：2026-12-02 给「多画面布局及坐标」页的表格一次写入 17 行）。

只做离线：读快照 → 逐行造 op、算预期 → 一次离线校验 → 写 plan.json。提交另跑 scripts/wiki_send.py。
不插图的几行用不着这么全，用 references/protocol.md「表格加行」里那个完整的小脚本。
行多、每行都要插图的，照这个结构改四处：TABLE / COLS（哪张表、表头对不对）、PLACE（每行落在哪）、row_cells（每行写什么）。

用法（在本文件所在目录）：
  source ../scripts/ones_env.sh <page_uuid> '' <数据目录>
  python3 -I -B add_table_rows.py <快照 json> <内容.md> <图片清单.json> <plan.json>
    快照 json       scripts/wiki_fetch.py 的输出（{version, type, data}）
    内容.md         每个 ### <标识> 下面一个代码块，块里每行是一段文本
    图片清单.json   scripts/wiki_upload.py 的输出：{"<标识>": {"desc": 资源 id, "width", "height"}}
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import jsonops  # noqa: E402
import table_rows  # noqa: E402
import tgrid  # noqa: E402

TABLE = 5        # 表格是根块 blocks[5]：先看 wiki_fetch.py 打印的根块一览
COLS = ("画面", "标识", "缩略图", "坐标", "万分之一误差表", "类型")
# (标识, 落点, 依据)。before：并进「依据」所在的首列合并组，插在「依据」那一行之前；after：另起一个画面组，放在「依据」这个组的最后一行之后
PLACE = [
    ("1x1", "before", "1x2"),
    ("2x1", "before", "2x7"), ("2x2", "before", "2x7"), ("2x3", "before", "2x7"), ("2x4", "before", "2x7"), ("2x5", "before", "2x7"),
    ("3x1", "before", "3x3"),
    ("4x1", "before", "4x3"), ("4x2", "before", "4x3"),
    ("5x1", "after", "4画面"),
    ("6x1", "before", "6x6"), ("6x2", "before", "6x6"),
    ("8x1", "before", "8x2"),
    ("9x1", "before", "9x2"),
    ("10x1", "before", "10x2"),
    ("12x1", "after", "11画面"),
    ("16x1", "after", "13画面"),
]


def row_cells(used, label, lines, img):
    """一行里第 1~5 列的内容：标识、缩略图（后面跟一个空文本块，与页上现有行一致）、坐标（一行一个文本块）；误差表、类型留空。"""
    return {1: [jsonops.text_block(used, label)],
            2: [jsonops.image_block(used, img["desc"], img["width"], img["height"]), jsonops.text_block(used)],
            3: [jsonops.text_block(used, line) for line in lines],
            4: [jsonops.text_block(used)], 5: [jsonops.text_block(used)]}


def place(doc, where, ref):
    """算出 (插在第几行, 并入哪个组)。"""
    if where == "before":
        hits = table_rows.find_rows(doc, TABLE, 1, ref)
        assert len(hits) == 1, (ref, hits)                # 「依据」必须是第 1 列里唯一的标识
        return hits[0], table_rows.group_cell(doc, TABLE, hits[0])
    hits = table_rows.find_rows(doc, TABLE, 0, ref)
    assert hits, ref
    return table_rows.group_span(doc, TABLE, table_rows.group_cell(doc, TABLE, hits[-1]))[1], None


def parse_md(path):
    """取「内容.md」里每个 ### <标识> 代码块的各行。"""
    modes, cur = {}, None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if line.startswith("### "):
            cur = line[4:].strip()
            modes[cur] = []
        elif line.startswith("```"):
            if cur is not None and modes[cur]:
                cur = None                               # 收尾的围栏
        elif cur is not None and line.strip():
            modes[cur].append(line.strip())
    return modes


def plan(snap_path, md_path, uploaded_path, out_path):
    snap = json.load(open(snap_path))
    coords, imgs = parse_md(md_path), json.load(open(uploaded_path))
    doc = snap["data"]
    header = tuple(tgrid.cell_text(doc, x).strip() if x else "" for x in table_rows.anchors(doc, TABLE)[0])
    assert header == COLS, f"blocks[{TABLE}] 的表头是 {header}，不是预期的 {COLS}"
    rows_before = tgrid.Grid(doc["blocks"][TABLE]).rows
    items, steps = [], []
    for label, where, ref in PLACE:
        assert not table_rows.find_rows(doc, TABLE, 1, label), f"{label} 页面上已有"
        used = jsonops.used_ids(doc)                     # 上一行加进去后文档变了，每轮重新收
        at_row, group = place(doc, where, ref)
        cells = row_cells(used, label, coords[label], imgs[label])
        if group is None:                                # 另起的画面组：第 0 列写「N画面」
            cells[0] = [jsonops.text_block(used, label.split("x")[0] + "画面")]
        op, new, info = table_rows.insert_row(doc, TABLE, at_row, cells, group=group, used=used)
        table_rows.check_insert(doc, new, TABLE, info)
        items.append({"summary": f"{label}：第 {at_row + 1} 行，{'并入已有画面组' if group else '新画面组'}", "op": op})
        steps.append((op, new))
        doc = new
    for it, inverse in zip(items, jsonops.validate(snap["data"], steps)):     # 攒成一次校验：每调一次 node 要加载约 4 秒前端包
        it["inverse"] = inverse
    jsonops.save_plan(out_path, os.environ["ONES_PAGE"], snap, items, doc)
    print(f"表格 {rows_before} -> {tgrid.Grid(doc['blocks'][TABLE]).rows} 行")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    plan(*sys.argv[1:5])
