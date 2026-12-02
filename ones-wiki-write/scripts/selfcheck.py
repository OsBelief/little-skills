"""离线自检：不连网，用一张合成的小表格把「加行」的几种情形各走一遍，顺带确认前端包能加载。

用法：python3 -I -B $SKILL/scripts/selfcheck.py
拿到本 skill 先跑一遍；改过 scripts/ 或重新下载前端包后再跑一遍。
"""
import copy
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import jsonops  # noqa: E402
import table_rows  # noqa: E402
import tgrid  # noqa: E402

T = 1       # 表格在 blocks[1]


def make_doc():
    """最小协同文档：一个标题块 + 一张 4 行 x 6 列的表。第 0 行表头；第 1~2 行首列是合并组「甲」；第 3 行首列是单行组「乙」。"""
    used = {"title", "tbl"}
    g1 = jsonops.new_id(used)
    rows = [["画面", "标识", "缩略图", "坐标", "误差表", "类型"],
            [g1, "甲一", "", "", "", ""],
            [None, "甲二", "", "", "", ""],          # 被合并盖住的格不在 children 里
            ["乙", "乙一", "", "", "", ""]]
    children = []
    doc = {"blocks": [{"id": "title", "type": "text", "text": [{"insert": "标题"}]},
                      {"id": "tbl", "type": "table", "rows": 4, "cols": 6, "children": children, g1 + "_rowSpan": 2}],
           "meta": {}, "authors": {}}
    for r, row in enumerate(rows):
        for k, text in enumerate(row):
            if text is None:
                continue
            cid = g1 if text == g1 else f"c{r}{k}"
            children.append(cid)
            doc[cid] = [jsonops.text_block(used, "甲" if text == g1 else text)]
    return doc


def view(doc):
    """每行每列的文本，被合并盖住的位置记作 〃。"""
    return [[tgrid.cell_text(doc, x) if x else "〃" for x in row] for row in table_rows.anchors(doc, T)]


def expect_abort(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except (AssertionError, RuntimeError):
        return
    raise AssertionError("应当被拦下，却通过了")


def main():
    checks = []

    def check(name, ok):
        checks.append(bool(ok))
        print(("通过  " if ok else "失败  ") + name)

    def add(doc, at_row, cells, group=None):
        ids = jsonops.used_ids(doc)
        op, new, info = table_rows.insert_row(doc, T, at_row, cells, group=group, used=ids)
        table_rows.check_insert(doc, new, T, info)
        return new, jsonops.validate(doc, [(op, new)])[0]

    def texts(label):
        ids = jsonops.used_ids(base)
        return {k: [jsonops.text_block(ids, f"{label}{k}")] for k in range(1, 6)}

    base = make_doc()
    cells = [k for k in base if k not in jsonops.DOC_KEYS]
    check("格 id 和块 id 都收到了、互不重复", len(cells) == 23 and len(jsonops.used_ids(base)) == 2 * len(cells) + 2)

    gid = table_rows.group_cell(base, T, 1)
    check("找到合并组的组格与范围（被盖住的行也算在组里）",
          gid == table_rows.group_cell(base, T, 2) and table_rows.group_span(base, T, gid) == (1, 3))
    check("按文本找行", table_rows.find_rows(base, T, 1, "甲二") == [2] and table_rows.find_rows(base, T, 0, "乙") == [3])

    new, inverse = add(base, 1, texts("新"), group=gid)
    check("并入合并组、插在组的最上面（组格的锚点上移到新行）",
          [r[1] for r in view(new)] == ["标识", "新1", "甲一", "甲二", "乙一"] and [r[0] for r in view(new)] == ["画面", "甲", "〃", "〃", "乙"]
          and new["blocks"][T][gid + "_rowSpan"] == 3)
    check("逆 op 回到原文", jsonops.apply(new, [inverse])[-1] == base)

    new, _ = add(base, 2, texts("新"), group=gid)
    check("并入合并组、插在组内靠下",
          [r[1] for r in view(new)] == ["标识", "甲一", "新1", "甲二", "乙一"] and [r[0] for r in view(new)] == ["画面", "甲", "〃", "〃", "乙"]
          and new["blocks"][T][gid + "_rowSpan"] == 3)

    new, _ = add(base, 3, texts("新"), group=gid)
    check("并入合并组、加在组的最后一行之后（下一行是别的组的首行，不能被挤位）",
          [r[1] for r in view(new)] == ["标识", "甲一", "甲二", "新1", "乙一"] and [r[0] for r in view(new)] == ["画面", "甲", "〃", "〃", "乙"]
          and new["blocks"][T].get("c30_rowSpan") is None)

    single = table_rows.group_cell(base, T, 3)
    new, _ = add(base, 3, texts("新"), group=single)
    check("并入单行组（rowSpan 键原本不存在）",
          [r[1] for r in view(new)] == ["标识", "甲一", "甲二", "新1", "乙一"] and [r[0] for r in view(new)] == ["画面", "甲", "〃", "乙", "〃"]
          and new["blocks"][T][single + "_rowSpan"] == 2)

    ids = jsonops.used_ids(base)
    full = {k: [jsonops.text_block(ids, f"全{k}")] for k in range(6)}
    new, _ = add(base, 3, full)
    check("新组插在中间", view(new)[3] == [f"全{k}" for k in range(6)] and [r[1] for r in view(new)] == ["标识", "甲一", "甲二", "全1", "乙一"]
          and new["blocks"][T]["rows"] == 5)
    new, _ = add(base, 4, full)
    check("新组加在末尾", view(new)[4] == [f"全{k}" for k in range(6)] and new["blocks"][T]["rows"] == 5)

    expect_abort(add, base, 2, full)
    check("拦下：不带 group 往被合并盖住的行插整行", True)
    expect_abort(add, base, 1, {k: v for k, v in texts("新").items() if k != 5}, group=gid)
    check("拦下：并入组时少给一列", True)
    expect_abort(add, base, 4, texts("新"), group=gid)
    check("拦下：落点超出了组的范围", True)

    img = jsonops.image_block(ids, "abc.png", 229, 138)["embedData"]
    key = hashlib.md5(b"abc.png").hexdigest()
    check("图片块的形态与编辑器写的一致（宽度百分比逐位相同）",
          img == {"src": "abc.png", "widthPercent": 22.539370078740156, key + "_width": 229, key + "_height": 138, "0_flex": 1})

    # 改富文本的 op 求不了逆：回放校验照做，逆 op 给 None
    doc = copy.deepcopy(base)
    op = ["c11", 0, "text", {"et": "rich-text", "e": [{"insert": "前·"}]}]
    got = jsonops.apply(doc, [op])[-1]
    check("富文本编辑：回放结果正确、逆 op 为 None", tgrid.cell_text(got, "c11") == "前·甲一" and jsonops.validate(doc, [(op, got)])[0] is None)
    expect_abort(jsonops.validate, doc, [(["c11", {"i": [jsonops.text_block(ids, "x")]}], doc)])
    check("拦下：往已有的格整体写入（缺 r；json1 的合法性检查拦不住，回放才暴露）", True)
    two = copy.deepcopy(base)
    two["c11"] = two["c11"] + [jsonops.text_block(ids, "加的")]
    swapped = copy.deepcopy(two)
    swapped["c11"] = swapped["c11"][::-1]
    inv = jsonops.validate(two, [(["c11", {"i": two["c11"][::-1], "r": True}], swapped)])[0]
    check("整格内容替换（也用来给格内的块重排）：块对象原样、只换顺序，逆 op 回到替换前",
          inv is not None and jsonops.apply(swapped, [inv])[-1] == two)
    op, exp, _ = table_rows.insert_row(base, T, 4, full, used=ids)
    jsonops.check_plan({"base": base, "ops": [{"summary": "示例", "op": op}], "expected": exp})
    check("plan 能从基准回放到 expected", True)

    print(f"\n{sum(checks)}/{len(checks)} 项通过")
    sys.exit(0 if all(checks) else 1)


if __name__ == "__main__":
    main()
