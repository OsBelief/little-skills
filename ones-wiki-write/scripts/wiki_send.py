"""把 plan.json 里的 op 提交到协同文档。不发布。

用法：python3 -I -B $SKILL/scripts/wiki_send.py <plan.json> [--skip N] [--until M]
  --skip N    前 N 个 op 已经生效（上次提交中断后接着提交）
  --until M   只提交到第 M 个（不含），默认全部
plan.json 由造 op 的脚本写出（格式见 jsonops.save_plan，示例见 examples/add_table_rows.py）。

流程：先离线回放，确认 plan 完好、页面对得上；连上后订阅，核对线上文档 = 基准 + 前 skip 个 op；逐条提交、等 ack；
最后重新取快照，与预期逐键比对。中途收到别人的 op、服务端报错或等回应超时，就停下来先报告线上版本。
"""
import json
import os
import ssl
import sys
import time

import websocket

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jsonops  # noqa: E402
import wiki_common as c  # noqa: E402
import wiki_fetch  # noqa: E402


def display_name():
    """本人最近一次发布的里程碑里记的显示名；握手带上它，操作记录才会正确归属。没发布过就是空串。"""
    me = os.environ["ONES_USER_UUID"]
    versions = c.view_get("/versions")["versions"]
    return next((v["createdBy"]["displayName"] for v in sorted(versions, key=lambda v: v["version"], reverse=True)
                 if (v.get("createdBy") or {}).get("userId") == me), "")


def connect_edit(name):
    """用编辑令牌握手；令牌过期就重新申请一次。"""
    token = c.editor_token("edit")
    for attempt in (1, 2):
        try:
            return wiki_fetch.connect("edit", token, displayName=name, avatarUrl="") + (token,)
        except wiki_fetch.AuthError:
            if attempt == 2:
                sys.exit("页面令牌重新申请后仍被拒：检查 ONES_TOKEN 是否过期")
            print("页面令牌已失效，重新申请")
            token = c.fetch_token("edit")


def send(plan_path, start, end):
    plan = json.load(open(plan_path))
    assert plan["page"] == c.PAGE, f"plan 是给页面 {plan['page']} 造的，当前环境是页面 {c.PAGE}"
    items = plan["ops"][start:end]
    assert items, "没有要提交的 op"
    jsonops.check_plan(plan)                      # plan 在磁盘上被改坏时在这里拦下
    ws, client_id, token = connect_edit(display_name())
    version, seq = None, 0

    def online_version(what):
        """出错时看一眼线上版本，分清「没写进去」和「写进去了但没等到 ack」。"""
        try:
            ws.send(json.dumps({"a": "f", "c": c.TEAM, "d": c.ref(), "v": None}))
            while True:
                m = json.loads(ws.recv())
                if m.get("a") == "f":
                    break
            print(f"中止：{what}。已确认 {seq} 条；线上文档现在 v{m['data']['v']}（基准 v{plan['base_version']}）")
        except Exception as e:  # noqa: BLE001
            print(f"中止：{what}。已确认 {seq} 条；查线上版本失败 {type(e).__name__}")

    def ask(msg, want, what=""):
        """发一条消息，等到 want 命中的回应为止；收到别人的 op、服务端报错或超时就中止并返回 None。"""
        ws.send(json.dumps(msg))
        deadline = time.time() + 30
        while time.time() < deadline:
            m = json.loads(ws.recv())
            if "error" in m or "err" in m:
                return online_version(f"{what}服务端报错 {json.dumps(c.mask(m.get('error', m.get('err'))), ensure_ascii=False)}")
            if m.get("a") == "op" and m.get("src") != client_id:
                return online_version(f"{what}收到别人的 op（有人在同时编辑）")
            if want(m):
                return m
            print("  忽略消息:", json.dumps(c.mask({k: v for k, v in m.items() if k != "op"}), ensure_ascii=False)[:200])
        return online_version(f"{what}等回应超时")

    try:
        m = ask({"a": "s", "c": c.TEAM, "d": c.ref(), "v": None}, lambda m: m.get("a") == "s", "订阅：")
        if not m:
            return
        version, live = m["data"]["v"], m["data"]["data"]          # 版本与快照都在 data 里
        done = jsonops.apply(plan["base"], [it["op"] for it in plan["ops"][:start]])[-1] if start else plan["base"]
        # authors / meta（版本、修改时间）由服务端维护，离线回放不出来，比对其余全部键；版本号单独比
        diff = jsonops.diff_docs(live, done)
        if diff or version != plan["base_version"] + start:
            return print(f"线上文档（v{version}）与「基准 v{plan['base_version']} + 前 {start} 个 op」不一致："
                         f"改动不同的键 {len(diff)} 个 {diff[:12]}。页面被别人改过，需要重新取快照、重新造 plan")
        print(f"页面 {c.PAGE}：线上 v{version} 与基准一致，提交 {len(items)} 个 op")
        for i, it in enumerate(items, 1):
            label = f"[{start + i}/{len(plan['ops'])}] {it.get('summary', '')} "
            m = ask({"a": "op", "c": c.TEAM, "d": c.ref(), "v": version, "src": client_id, "seq": i, "x": {}, "op": it["op"]},
                    lambda m: m.get("a") == "op" and m.get("seq") == i, label)
            if not m:
                return
            assert m["v"] == version, (m["v"], version)         # ack 里的 v 是这个 op 所基于的版本，生效后是 v+1
            version += 1
            seq = i
            print(f"{label}ack v{version - 1} -> v{version}")
        m = ask({"a": "f", "c": c.TEAM, "d": c.ref(), "v": None}, lambda m: m.get("a") == "f", "重新取快照：")
        if not m:
            return
        final = m["data"]["data"]
        json.dump({"version": m["data"]["v"], "data": final}, open(os.path.join(c.DATA, "snap.after.json"), "w"), ensure_ascii=False)
        want = jsonops.apply(done, [it["op"] for it in items])[-1]
        diff = jsonops.diff_docs(final, want)
        ok = not diff and m["data"]["v"] == version == plan["base_version"] + start + len(items)
        print(f"复核{'通过' if ok else '未通过'}：文档 v{m['data']['v']}，与预期不一致的键 {len(diff)} 个 {diff[:10]}"
              f"\n没有发布：请在编辑器里检查后自己点发布。要撤销，用编辑器的历史版本回到写入前。")
    finally:
        ws.close()


if __name__ == "__main__":
    opt = lambda k, d: int(sys.argv[sys.argv.index(k) + 1]) if k in sys.argv else d  # noqa: E731
    path = sys.argv[1]
    send(path, opt("--skip", 0), opt("--until", len(json.load(open(path))["ops"])))
