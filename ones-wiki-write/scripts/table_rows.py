"""给协同文档里的表格加一行：造 op、算出预期文档、还原网格核对。只做离线部分，提交见 wiki_send.py。

表格块只存 children（格 id 的顺序列表）和 rows/cols、若干「<格id>_rowSpan/_colSpan」；被合并盖住的格不在 children 里，
渲染时按「下一个空位」依次放（tgrid.Grid）。所以加一行的关键是新格在 children 里插的位置——下面的写法与编辑器自己加行时一致。
"""
import copy

import jsonops
import tgrid


def anchors(doc, tindex):
    """表格每行的锚点格 id，按列排；被合并盖住的位置是 None。"""
    g = tgrid.Grid(doc["blocks"][tindex])
    return [[g.g[r][k][0] if not g.g[r][k][1] else None for k in range(g.cols)] for r in range(g.rows)]


def find_rows(doc, tindex, col, text):
    """第 col 列的格文本等于 text 的行号（0 起）。"""
    return [r for r, row in enumerate(anchors(doc, tindex)) if row[col] and tgrid.cell_text(doc, row[col]).strip() == text]


def group_cell(doc, tindex, row, col=0):
    """row 行第 col 列的格子所在的纵向合并组的组格 id（没合并过就是它自己）。被盖住的位置也算在组里。"""
    return tgrid.Grid(doc["blocks"][tindex]).g[row][col][0]


def group_span(doc, tindex, gid):
    """组格 gid 的范围：(首行, 末行的下一行)。"""
    tbl = doc["blocks"][tindex]
    top = next(r for r, row in enumerate(anchors(doc, tindex)) if gid in row)
    return top, top + tbl.get(gid + "_rowSpan", 1)


def insert_row(doc, tindex, at_row, cells, group=None, used=None):
    """在表 tindex 的第 at_row 行（0 起）之前插入一行（at_row 等于行数时加在末尾）。

    返回 (op, 新文档, 核对用的信息)。cells 是 {列号: [块…]}，新行每一列的内容。
    group：新行要并入的首列合并组的组格 id——该列沿用组格、rowSpan 加 1，cells 里不用给；at_row 取组的首行到「末行的下一行」。
    不给 group 时 cells 要给满所有列，且 at_row 那一行不能被上面的合并格盖住。
    shortcut: 只支持首列的纵向合并组；别的合并结构照编辑器历史里同类的 op 现写。
    """
    used = jsonops.used_ids(doc) if used is None else used
    tbl = doc["blocks"][tindex]
    g = tgrid.Grid(tbl)
    rows = anchors(doc, tindex)
    assert 0 <= at_row <= g.rows, f"at_row={at_row} 超出表格（{g.rows} 行）"
    children = list(tbl["children"])
    exp = copy.deepcopy(doc)
    span_op = None
    if group is None:
        assert sorted(cells) == list(range(g.cols)), f"cells 要给满 {g.cols} 列，现在只有 {sorted(cells)}"
        if at_row < g.rows:
            assert all(rows[at_row]), f"第 {at_row} 行有被合并盖住的格：要加在合并组里请传 group=组格 id"
            at = min(children.index(x) for x in rows[at_row])
        else:
            at = len(children)
    else:
        assert sorted(cells) == list(range(1, g.cols)), f"并入首列的合并组时 cells 要给满第 1~{g.cols - 1} 列，现在只有 {sorted(cells)}"
        top = group_span(doc, tindex, group)[0]
        span = tbl.get(group + "_rowSpan", 1)
        assert rows[top][0] == group, f"{group} 不是这张表首列的合并组格"
        assert top <= at_row <= top + span, f"at_row={at_row} 不在组 {group} 的范围内（第 {top} 到 {top + span} 行）"
        if at_row == g.rows:
            at = len(children)
        else:
            # 新格要正好落在「组盖住的首列之外的第一个空位」上，所以插在落点行里第一个会被放到新行之后的格之前：
            # 落点行在组内（组格已在上方或就是本行首列）→ 是它第 1 列起的第一个格；
            # 落点行在组的下一行（首列是别的格）→ 是它最靠前的格，否则那个首列格会被挤进新行
            rest = [x for k, x in enumerate(rows[at_row]) if k and x] if at_row < top + span else [x for x in rows[at_row] if x]
            assert rest, f"第 {at_row} 行没有可参照的格"
            at = min(children.index(x) for x in rest)
        span_op = [group + "_rowSpan", {"i": span + 1, "r": True} if group + "_rowSpan" in tbl else {"i": span + 1}]
        exp["blocks"][tindex][group + "_rowSpan"] = span + 1
    new_cells = {k: jsonops.new_id(used) for k in sorted(cells)}
    for k, cid in new_cells.items():
        exp[cid] = cells[k]
    children[at:at] = list(new_cells.values())
    exp["blocks"][tindex]["children"], exp["blocks"][tindex]["rows"] = children, tbl["rows"] + 1
    table_ops = [["children", {"i": children, "r": True}], ["rows", {"i": tbl["rows"] + 1, "r": True}]] + ([span_op] if span_op else [])
    root = [[cid, {"i": cells[k]}] for k, cid in new_cells.items()] + [["blocks", tindex] + sorted(table_ops, key=lambda x: x[0])]
    return sorted(root, key=lambda x: x[0]), exp, {"at_row": at_row, "cells": new_cells, "group": group}


def check_insert(before, after, tindex, info):
    """核对回放结果：新表格 = 旧表格在 at_row 处插一行，新行的格正是刚建的那些（并入组时首列是组格），其余位置逐格不变。"""
    gb, ga = tgrid.Grid(before["blocks"][tindex]), tgrid.Grid(after["blocks"][tindex])
    at_row, new_cells, gid = info["at_row"], info["cells"], info["group"]
    assert (ga.rows, ga.cols) == (gb.rows + 1, gb.cols), (ga.rows, ga.cols, gb.rows, gb.cols)
    for r in range(gb.rows):                    # 旧有的行整行不变；并入组且插在组最上面时，原组格从锚点变成被盖住
        nr = r if r < at_row else r + 1
        for k in range(ga.cols):
            new, old = ga.g[nr][k], gb.g[r][k]
            assert new[0] == old[0], (nr, k, new, old)
            assert new[1] == old[1] or (k == 0 and new[0] == gid and new[1] > old[1]), (nr, k, new, old)
    for k in range(ga.cols):                    # 新行：给了内容的列是新格（锚点），并入组时首列是组格（锚点或被上方盖住）
        assert ga.g[at_row][k][0] == (new_cells[k] if k in new_cells else gid), (at_row, k, ga.g[at_row][k])
        assert k not in new_cells or not ga.g[at_row][k][1], (at_row, k, ga.g[at_row][k])
