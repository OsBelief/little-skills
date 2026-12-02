"""只读：按发布里程碑分段拉文档的历史 op，存成 <数据目录>/ops.all.json（按版本升序）。

编辑器自己怎么写某种改动，看这里最准。打印某个版本的 op：python3 -I -B $SKILL/scripts/opp.py <数据目录>/ops.all.json <版本号>...
未发布区间的 op 读不到（接口 404）。
用法：python3 -I -B $SKILL/scripts/wiki_history.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wiki_common as c  # noqa: E402


def main():
    milestones = sorted({v["version"] for v in c.view_get("/versions")["versions"]})
    allops = {}
    for prev, before in zip([None] + milestones, milestones):      # 里程碑 id 可能重复，先去重
        params = {"withOp": "true", **({"from": prev} if prev else {})}
        ops = c.view_get(f"/versions/before/{before}", params)["ops"]
        for o in ops:
            allops[o["v"]] = o
        print(f"before {before} from {prev}: {len(ops)} 条")
    vs = sorted(allops)
    missing = [v for v in range(vs[0], vs[-1] + 1) if v not in allops]
    out = os.path.join(c.DATA, "ops.all.json")
    os.makedirs(c.DATA, mode=0o700, exist_ok=True)
    json.dump([allops[v] for v in vs], open(out, "w"), ensure_ascii=False)
    print(f"共 {len(vs)} 条，v{vs[0]} 到 v{vs[-1]}，缺 {len(missing)} 个版本；已存 {out}")


if __name__ == "__main__":
    main()
