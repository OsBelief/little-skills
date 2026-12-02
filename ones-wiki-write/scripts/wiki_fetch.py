"""只读：连上协同编辑器的 WebSocket，握手后取文档快照（含未发布的改动）。另外能取已发布内容、下载页面上的图片。

用法：python3 -I -B $SKILL/scripts/wiki_fetch.py [view|edit]         取快照，存 <数据目录>/snap.<action>.json，形态 {version, type, data}
      python3 -I -B $SKILL/scripts/wiki_fetch.py --published          已发布内容存 <数据目录>/published.json，打印它与快照不同的键
      python3 -I -B $SKILL/scripts/wiki_fetch.py --image <资源 id或前缀>   下载一张图片到 <数据目录>/，打印路径
输出里的长串一律打码。
"""
import json
import os
import ssl
import sys
import time

import websocket

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jsonops  # noqa: E402
import tgrid  # noqa: E402
import wiki_common as c  # noqa: E402

HS_OPTIONS = {"ping": {"interval": 50000, "timeout": 150000}}


class AuthError(Exception):
    """页面令牌过期或不对：服务端回 {"err":1001,"msg":"user auth error"}。"""


def connect(action, token, **auth_extra):
    """建连并握手，返回 (ws, clientId)。auth_extra 是握手里额外的身份字段（displayName、avatarUrl）。握手被拒抛 AuthError。"""
    ws = websocket.create_connection(c.ws_url(), sslopt={"cert_reqs": ssl.CERT_NONE}, origin=c.HOST, timeout=30)
    client_id = c.new_client_id()
    auth = {"appId": c.TEAM, "docId": c.ref(), "userId": os.environ["ONES_USER_UUID"],
            "permission": "w" if action == "edit" else "r", "token": token, **auth_extra}
    ws.send(json.dumps({"a": "hs", "id": client_id, "auth": auth, "options": HS_OPTIONS}))
    deadline = time.time() + 20
    while time.time() < deadline:
        m = json.loads(ws.recv())
        if m.get("a") == "hs":
            return ws, client_id
        if "err" in m:
            ws.close()
            raise AuthError(c.mask(json.dumps(m, ensure_ascii=False)))
    ws.close()
    raise TimeoutError("握手没有回应")


def fetch_once(action, token):
    """握手后取一次快照，返回 (版本, 文档)。"""
    ws, _ = connect(action, token)
    try:
        ws.send(json.dumps({"a": "f", "c": c.TEAM, "d": c.ref(), "v": None}))      # 只取快照用 "f"，订阅用 "s"
        deadline = time.time() + 30
        while time.time() < deadline:
            m = json.loads(ws.recv())
            if m.get("a") == "f":
                if "error" in m:
                    raise RuntimeError(f"取快照出错：{json.dumps(m['error'], ensure_ascii=False)[:300]}")
                return m["data"]["v"], m["data"]["data"]
            if "err" in m:
                raise AuthError(c.mask(json.dumps(m, ensure_ascii=False)))
        raise TimeoutError("取快照超时")
    finally:
        ws.close()


def published():
    """读者现在看到的内容（已发布）。存成 <数据目录>/published.json；数据目录里有快照时顺带说出两者差在哪。"""
    pub = c.rest_content()
    os.makedirs(c.DATA, mode=0o700, exist_ok=True)
    out = os.path.join(c.DATA, "published.json")
    json.dump(pub, open(out, "w"), ensure_ascii=False)
    print(f"已发布内容已存 {out}")
    snap = os.path.join(c.DATA, "snap.view.json")
    if os.path.exists(snap):
        diff = jsonops.diff_docs(json.load(open(snap))["data"], pub)
        print(f"与快照内容不同的键：{len(diff)} 个 {diff[:12]}" + ("" if diff else "（没有未发布的改动）"))


def image(key):
    """下载一张页面上已上传的图片到 <数据目录>/，打印路径。key 是资源 id，或它在 tgrid 输出里显示的前缀（<img:前 12 位…>）。"""
    snap = os.path.join(c.DATA, "snap.view.json")
    if not os.path.exists(snap):
        sys.exit("数据目录里没有快照：先跑一次 wiki_fetch.py")
    srcs = {b["embedData"]["src"] for blocks in json.load(open(snap))["data"].values() if isinstance(blocks, list)
            for b in blocks if isinstance(b, dict) and str(b.get("embedData", {}).get("src", "")).startswith(key)}
    assert len(srcs) == 1, f"「{key}」对上 {len(srcs)} 张图，要唯一"
    src = srcs.pop()
    os.makedirs(c.DATA, mode=0o700, exist_ok=True)
    out = os.path.join(c.DATA, os.path.basename(src))
    open(out, "wb").write(c.fetch_image(src))
    print(out)


def main():
    if sys.argv[1:2] == ["--published"]:
        return published()
    if sys.argv[1:2] == ["--image"]:
        return image(sys.argv[2])
    action = sys.argv[1] if len(sys.argv) > 1 else "view"
    assert action in ("view", "edit"), "action 只能是 view 或 edit"
    token = c.editor_token(action)
    try:
        version, doc = fetch_once(action, token)
    except AuthError:
        print("页面令牌已失效，重新申请")
        version, doc = fetch_once(action, c.fetch_token(action))
    os.makedirs(c.DATA, mode=0o700, exist_ok=True)
    out = os.path.join(c.DATA, f"snap.{action}.json")
    json.dump({"version": version, "type": "http://sharejs.org/types/JSONv1", "data": doc}, open(out, "w"), ensure_ascii=False)
    print(f"页面 {c.PAGE} 文档 {c.ref()}：version {version}，已存 {out}")
    print("根块：")
    print(tgrid.describe(doc))


if __name__ == "__main__":
    main()
