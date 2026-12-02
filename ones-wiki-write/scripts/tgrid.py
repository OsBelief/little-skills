"""协同文档里的表格：照编辑器 TableGrid.fillGrid 的算法（前端包 lI 类）把表格块还原成网格。

children 按顺序放到「下一个空位」；带 rowSpan/colSpan 的格子把覆盖到的位置都占上；被合并覆盖的位置标成虚拟格。
越界的合并会让后面的格子被往右/往下挤——这里如实还原，不替它修正。

把某张表打成文本看：python3 -I -B tgrid.py <快照 json 或 plan.json> <表下标> [每格最多字符数]
给 plan.json 时打印的是全部 op 生效之后的表格（expected）。
"""
import json
import sys


def blocks_text(blocks):
    """几个块拼成的文本：文本块取文字，图片块记作 <img:资源id前12位>，块之间用 ⏎ 隔开。"""
    out = []
    for b in blocks:
        if b.get("type") == "embed":
            out.append("<img:%s>" % (b.get("embedData", {}).get("src", "")[:12] or "∅"))
        elif "text" in b:
            out.append("".join(x.get("insert", "") if isinstance(x.get("insert"), str) else "" for x in b["text"]))
        else:
            out.append("<%s>" % b.get("type"))
    return " ⏎ ".join(out)


def cell_text(doc, cid, limit=None):
    """一个格里所有块拼成的文本。"""
    text = blocks_text(doc.get(cid, []))
    return text if limit is None or len(text) <= limit else text[:limit] + "…"


class Grid:
    def __init__(self, table):
        self.table = table
        self.rows, self.cols = table["rows"], table["cols"]
        self.g = [[None] * self.cols for _ in range(self.rows)]     # g[行][列] = (格 id, 是否被合并盖住)
        self.order = []            # children 的顺序号 -> (row, col)
        col = row = 0
        for idx, cid in enumerate(table["children"]):
            cs, rs = table.get(cid + "_colSpan", 1), table.get(cid + "_rowSpan", 1)
            if row + rs > self.rows or col + cs > self.cols:
                raise ValueError(f"合并越界：{cid} rowSpan={rs} colSpan={cs} 放在 ({row},{col})，表格 {self.rows}x{self.cols}")
            for dr in range(rs):
                for dc in range(cs):
                    self.g[row + dr][col + dc] = (cid, dr != 0 or dc != 0)
            self.order.append((row, col))
            nxt = self.next_empty(col, row)
            if nxt is None:
                if idx != len(table["children"]) - 1:
                    raise ValueError("invalid table data, no next empty cell")
                break
            col, row = nxt

    def next_empty(self, col, row):
        c, r = col, row
        while True:
            c += 1
            if c == self.cols:
                c, r = 0, r + 1
            if r >= self.rows:
                return None
            if self.g[r][c] is None:
                return c, r


def describe(doc):
    """根块一览：下标、id、类型，表格给行列数，其余给开头的一段文字。"""
    lines = []
    for i, b in enumerate(doc["blocks"]):
        if b.get("type") == "table":
            g = Grid(b)
            extra = f"表格 {g.rows} 行 x {g.cols} 列"
        else:
            extra = cell_text({b["id"]: [b]}, b["id"], 30)
        lines.append(f"  blocks[{i}]  {b['id']}  {b.get('type')}  {extra}")
    return "\n".join(lines)


def dump(doc, tindex, width=24):
    """把表格按行列打成文本，每格最多 width 个字符，被合并盖住的位置记作 〃。"""
    g = Grid(doc["blocks"][tindex])
    return "\n".join(f"r{r:<3d} " + " | ".join("〃" if covered else cell_text(doc, cid, width) for cid, covered in g.g[r])
                     for r in range(g.rows))


if __name__ == "__main__":
    j = json.load(open(sys.argv[1]))
    print(dump(j.get("expected") or j.get("data") or j, int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 24))
