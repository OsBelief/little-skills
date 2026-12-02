"""json1 op 的离线工具：调 json1_node.js（编辑器自己的 json1 实现）做校验、回放、求逆，外加块的构造器和 plan 文件的读写。

全部离线，不依赖 ONES 环境变量。每调一次 node 要加载约 4 秒前端包，所以尽量把多个 op 攒成一次 validate / apply。
"""
import hashlib
import json
import os
import random
import string
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
DOC_KEYS = ("blocks", "meta", "authors", "comments", "commentators")     # 文档顶层里不是「格 id」的键
ALPHABET = string.ascii_letters + string.digits + "_"


def node(mode, payload):
    r = subprocess.run(["node", os.path.join(HERE, "json1_node.js"), mode], input=json.dumps(payload), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"json1_node.js {mode} 异常退出：{r.stderr.strip()[:500]}")
    out = json.loads(r.stdout)
    if not out.get("ok"):
        raise RuntimeError(str(out.get("error", ""))[:500])
    return out


def apply(doc, ops):
    """离线回放，返回每个 op 之后的文档（列表长度与 ops 相同）。"""
    return node("apply", {"snapshot": doc, "ops": ops})["results"]


def validate(doc, steps):
    """校验一串按顺序作用的 (op, 预期文档)：op 合法、回放结果等于预期、逆 op 能回到作用前的文档。

    返回每个 op 的逆 op；改了富文本的 op 求不了逆，对应位置是 None（回滚要走编辑器的历史版本）。
    """
    out = node("validate", {"snapshot": doc, "steps": [{"op": op, "expect": exp} for op, exp in steps]})
    assert len(out["steps"]) == len(steps)
    for i, (st, (op, exp)) in enumerate(zip(out["steps"], steps), 1):
        assert st["applied"], f"第 {i} 个 op 的回放结果与预期不一致"
        if st["inverse"] is None:
            print(f"警告：第 {i} 个 op 求不了逆（{st['invertError']}），回滚要走编辑器的历史版本")
    inverses = [st["inverse"] for st in out["steps"]]
    print(f"离线校验通过：{len(steps)} 个 op 合法、回放结果 = 预期文档，逆 op {sum(x is not None for x in inverses)}/{len(steps)} 个可求")
    return inverses


def used_ids(doc):
    """文档里已占用的 id：所有格 id 和所有块的 id。新 id 不能与它们重复。"""
    cells = [k for k, v in doc.items() if k not in DOC_KEYS and isinstance(v, list)]
    blocks = [b for k in cells for b in doc[k]] + doc["blocks"]
    return set(cells) | {b["id"] for b in blocks if isinstance(b, dict) and "id" in b}


def new_id(used):
    """照编辑器的 id：首字符字母 + 8 位随机（字母、数字、下划线），不与 used 重复。"""
    while True:
        i = random.choice(string.ascii_letters) + "".join(random.choice(ALPHABET) for _ in range(8))
        if i not in used:
            used.add(i)
            return i


def text_block(used, text=""):
    """文本块。text 为空就是编辑器新建格子时放的空块。"""
    return {"id": new_id(used), "type": "text", "text": [{"insert": text}] if text else []}


def image_block(used, src, width, height):
    """图片块，字段与编辑器插入图片时写的一致。src 是 wiki_upload.py 拿到的资源 id；width/height 是图片的像素尺寸。"""
    key = hashlib.md5(src.encode()).hexdigest()
    return {"id": new_id(used), "type": "embed", "embedType": "image", "align": "left",
            "embedData": {"src": src, "widthPercent": width / 1016 * 100, f"{key}_width": width, f"{key}_height": height, "0_flex": 1}}


def save_plan(path, page, snap, items, expected):
    """写 plan.json：页面、基准版本与基准文档、每个 op 及其逆 op、预期最终文档。wiki_send.py 只认这个格式。"""
    plan = {"page": page, "base_version": snap["version"], "base": snap["data"], "ops": items, "expected": expected}
    json.dump(plan, open(path, "w"), ensure_ascii=False)
    print(f"plan 写入 {path}：{len(items)} 个 op，版本 {snap['version']} -> {snap['version'] + len(items)}，逆 op "
          f"{sum(it['inverse'] is not None for it in items)}/{len(items)} 个")


def check_plan(plan):
    """从基准把 plan 里的 op 顺序回放，确认最终文档等于 expected（plan 被改坏时在这里拦下）。"""
    got = apply(plan["base"], [it["op"] for it in plan["ops"]])
    assert got and got[-1] == plan["expected"], "plan 里的 op 回放不到 expected"


def diff_docs(a, b, skip=("authors", "meta")):
    """逐键比较两份文档，返回内容不同的键（authors / meta 由服务端维护，默认不比）。"""
    return sorted(k for k in set(a) | set(b) if k not in skip and a.get(k) != b.get(k))
