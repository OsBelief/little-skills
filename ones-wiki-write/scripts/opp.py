"""json1 op 的解析与紧凑打印。

op 是一个扁平列表，元素有三种：
  标量（键）        —— 紧跟在前面的路径后面
  字典（操作）      —— 作用在当前路径上
  列表（子下降）    —— 相对当前容器再下降，内部又是「键… + 操作 / 子下降」
parse_op 把它摊平成 [(路径, 操作字典), ...]。
"""
import json


def parse_op(op, base=()):
    """摊平成 [(路径 tuple, 操作 dict)]。"""
    out, path, i = [], list(base), 0
    while i < len(op):
        item = op[i]
        if isinstance(item, (str, int)) and not isinstance(item, bool):
            path.append(item)
            i += 1
        elif isinstance(item, dict):
            out.append((tuple(path), item))
            parent = path[:-1]
            i += 1
            while i < len(op) and isinstance(op[i], list):
                out += parse_op(op[i], parent)     # 子下降相对于当前操作目标的父容器
                i += 1
            if i < len(op):
                path = list(base)                  # 子下降之后不能再跟标量；跟了就是新组件，从根重新开始
        elif isinstance(item, list):
            out += parse_op(item, path)            # 只有路径没有操作时，子下降相对该路径本身
            i += 1
        else:
            raise ValueError(f"非法 op 元素 {item!r}")
    return out


def short(v, n=70):
    text = json.dumps(v, ensure_ascii=False)
    return text if len(text) <= n else text[:n] + f"…(len {len(text)})"


def describe(path, d):
    parts = []
    for k, v in d.items():
        if k == "i" and isinstance(v, list) and len(v) > 6:
            parts.append(f"i=list[{len(v)}] {short(v[:3], 90)}…{short(v[-2:], 70)}")
        elif k == "i" and isinstance(v, list):
            parts.append("i=" + short([{kk: vv for kk, vv in b.items() if kk != "text"} if isinstance(b, dict) else b for b in v], 220))
        else:
            parts.append(f"{k}={short(v, 200)}")
    return json.dumps(list(path), ensure_ascii=False) + " {" + ", ".join(parts) + "}"


def p_op(op):
    return "\n".join(describe(path, d) for path, d in parse_op(op))


if __name__ == "__main__":
    import sys
    ops = json.load(open(sys.argv[1]))
    by = {o["v"]: i for i, o in enumerate(ops)}
    for v in map(int, sys.argv[2:]):
        o = ops[by[v]]
        print(f"===== v{v} seq={o['seq']} m={o['m']}")
        print(p_op(o["op"]))
