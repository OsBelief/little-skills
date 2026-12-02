"""提交脚本（wiki_send.py）的离线自检：起一个假的协同编辑器服务端，把提交、等 ack、复核和几种中止情形走一遍。不连 ONES。

用法：python3 -I -B $SKILL/scripts/selfcheck_send.py
改过 wiki_send.py / wiki_fetch.py 后跑一遍。
"""
import base64
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import socket
import struct
import sys
import tempfile
import threading
from types import SimpleNamespace

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("ONES_PAGE", "selfcheck")            # 导入 wiki_common 要有页面 id；下面的用例会把它指向假服务端
os.environ.setdefault("ONES_USER_UUID", "selfcheck-user")
SCRATCH = tempfile.mkdtemp(prefix="ones-wiki-selfcheck-")     # 自检只用这份临时目录：不碰真实的数据目录，免得合成的 plan.json 盖掉真的
os.environ["ONES_WIKI_DIR"] = SCRATCH
import jsonops  # noqa: E402
import table_rows  # noqa: E402
import wiki_common as c  # noqa: E402
import wiki_send  # noqa: E402
from selfcheck import T, make_doc  # noqa: E402


def read_frame(conn):
    """读一个 WebSocket 帧（客户端发来的帧带掩码）。"""
    def exact(n):
        buf = b""
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("对端关闭")
            buf += chunk
        return buf

    head = exact(2)
    opcode, masked, length = head[0] & 0x0F, head[1] & 0x80, head[1] & 0x7F
    if length == 126:
        length = struct.unpack(">H", exact(2))[0]
    elif length == 127:
        length = struct.unpack(">Q", exact(8))[0]
    mask = exact(4) if masked else b""
    data = bytearray(exact(length))
    for i in range(length):
        data[i] ^= mask[i % 4]
    return opcode, bytes(data)


def write_frame(conn, text):
    data = text.encode()
    assert len(data) < 65536
    conn.sendall(bytes([0x81, 126]) + struct.pack(">H", len(data)) + data)


class FakeServer:
    """只认 hs / s / f / op 四种消息。每收到一个 op 就回 ack 并把文档换成 docs 里的下一份（模拟服务端应用了这个 op）。
    script：{消息类型: [预设回应…]}，预设回应会抢在该类型的正常应答之前发出，用来模拟别人的 op、服务端报错。"""

    def __init__(self, version, doc, docs, script=None):
        script = script or {}
        self.version, self.doc, self.docs, self.script, self.received = version, doc, list(docs), {k: list(v) for k, v in script.items()}, []
        self.lock = threading.Lock()
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        conn, _ = self.sock.accept()
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += conn.recv(4096)
        key = re.search(rb"Sec-WebSocket-Key: (.*)\r\n", buf).group(1).strip()
        ok = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: "
                     + ok + b"\r\n\r\n")
        try:
            while True:
                opcode, data = read_frame(conn)
                if opcode == 8:
                    break
                m = json.loads(data)
                self.received.append(m)
                with self.lock:
                    if self.script.get(m["a"]):
                        write_frame(conn, json.dumps(self.script[m["a"]].pop(0)))
                    elif m["a"] == "hs":
                        write_frame(conn, json.dumps({"a": "hs"}))
                    elif m["a"] in ("s", "f"):
                        write_frame(conn, json.dumps({"a": m["a"], "data": {"v": self.version, "data": self.doc}}))
                    elif m["a"] == "op":
                        write_frame(conn, json.dumps({"a": "op", "v": m["v"], "src": m["src"], "seq": m["seq"]}))
                        self.doc, self.version = self.docs.pop(0), self.version + 1
        except (ConnectionError, OSError):
            pass


def make_plan(n):
    """造一个给合成表格加 n 行的 plan：每行一个 op。"""
    base = make_doc()
    doc, items, steps = base, [], []
    for i in range(n):
        ids = jsonops.used_ids(doc)
        gid = table_rows.group_cell(doc, T, 1 + i)
        cells = {k: [jsonops.text_block(ids, f"第{i}行{k}")] for k in range(1, 6)}
        op, new, info = table_rows.insert_row(doc, T, 1 + i, cells, group=gid, used=ids)
        items.append({"summary": f"第{i}行", "op": op})
        steps.append((op, new))
        doc = new
    return {"page": "testpage", "base_version": 100, "base": base, "ops": items, "expected": doc}, [s[1] for s in steps]


def main():
    checks = []

    def check(name, ok, detail=""):
        checks.append(bool(ok))
        print(("通过  " if ok else "失败  ") + name + (f"   [{detail}]" if not ok and detail else ""))

    def run(version, script):
        plan, docs = make_plan(2)
        path = os.path.join(c.DATA, "plan.json")
        json.dump(plan, open(path, "w"))
        server = FakeServer(version, plan["base"], docs, script)
        c.HOST = f"http://127.0.0.1:{server.sock.getsockname()[1]}"
        c.BASE = f"{c.HOST}/wiki/api/wiki/editor"
        c.PAGE, c.ref = "testpage", (lambda: "testref")
        c.editor_token = lambda action="edit": "t"
        c.fetch_token = lambda action="edit": "t"
        wiki_send.display_name = lambda: "自检"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            wiki_send.send(path, 0, len(plan["ops"]))
        return out.getvalue(), server

    foreign = {"a": "op", "src": "someone-else", "seq": 1, "v": 100, "op": []}
    text, server = run(100, {})
    ops = [m for m in server.received if m["a"] == "op"]
    hs = next(m for m in server.received if m["a"] == "hs")
    check("版本一致：两个 op 依次提交、都拿到 ack、复核通过",
          "复核通过" in text and "中止" not in text and [m["v"] for m in ops] == [100, 101] and [m["seq"] for m in ops] == [1, 2]
          and server.version == 102, text.strip()[-200:])
    check("提交的 op 带对文档坐标与版本，握手带显示名",
          all(m["c"] == c.TEAM and m["d"] == "testref" and m["x"] == {} and m["v"] == m_v for m, m_v in zip(ops, [100, 101]))
          and hs["auth"]["displayName"] == "自检" and hs["auth"]["permission"] == "w")

    text, server = run(100, {"s": [foreign]})
    check("订阅时就收到别人的 op：一个 op 都不发，报告线上版本",
          "收到别人的 op" in text and "线上文档现在 v100" in text and not [m for m in server.received if m["a"] == "op"], text.strip()[-200:])

    text, server = run(100, {"s": [{"err": 1001, "msg": "user auth error", "name": "AuthError"}]})
    check("订阅时服务端报错：一个 op 都不发", "服务端报错" in text and "中止" in text and not [m for m in server.received if m["a"] == "op"],
          text.strip()[-200:])

    text, server = run(100, {"op": [{"err": 500, "msg": "boom"}]})
    ops = [m for m in server.received if m["a"] == "op"]
    check("第一个 op 被服务端拒绝：停下，不继续提交第二个", "服务端报错" in text and "已确认 0 条" in text and len(ops) == 1, text.strip()[-200:])

    text, server = run(100, {"op": [foreign]})
    ops = [m for m in server.received if m["a"] == "op"]
    check("等 ack 时别人的 op 先到：停下，如实报告已确认 0 条", "收到别人的 op" in text and "已确认 0 条" in text and len(ops) == 1, text.strip()[-200:])

    text, server = run(107, {})
    check("线上版本与基准不一致：一个 op 都不发", "不一致" in text and not [m for m in server.received if m["a"] == "op"], text.strip()[-200:])

    # 查看令牌过期在 REST 上是 403：view_get / fetch_image 自己续一次；别的状态码原样抛出
    calls, renewed = [], []
    c.editor_token = lambda action="edit": "stale"
    c.fetch_token = lambda action="edit": renewed.append(action) or "fresh"

    class Resp:
        def __init__(self, status, body):
            self.status_code, self.content, self.body = status, body, body

        def json(self):
            return self.body

        def raise_for_status(self):
            if self.status_code >= 400:
                raise requests.HTTPError(str(self.status_code), response=self)

    def fake_get(url, params=None, headers=None, **kw):
        calls.append((url, headers[c.AUTH_HDR]))
        if headers[c.AUTH_HDR] == "stale":
            return Resp(403, {"message": "Forbidden resource"})
        return Resp(200, b"PNGDATA" if "/resources/" in url else {"versions": [1]})

    c.requests = SimpleNamespace(get=fake_get, HTTPError=requests.HTTPError)
    check("查看令牌过期（REST 403）：重新申请后再读一次", c.view_get("/versions") == {"versions": [1]} and renewed == ["view"]
          and [h for _, h in calls] == ["stale", "fresh"], calls)
    check("读图：资源 id 按 encodeURIComponent 转义，返回图片字节",
          c.fetch_image("a+b=c.png") == b"PNGDATA" and calls[-1][0].endswith("/resources/a%2Bb%3Dc.png"), calls[-1])
    c.requests = SimpleNamespace(get=lambda url, **kw: Resp(404, {"message": "no"}), HTTPError=requests.HTTPError)
    n = len(renewed)
    try:
        c.view_get("/versions/before/1")
        raised = False
    except requests.HTTPError:
        raised = True
    check("404（比如未发布区间的历史 op）原样抛出，不去续令牌", raised and len(renewed) == n)

    print(f"\n{sum(checks)}/{len(checks)} 项通过")
    shutil.rmtree(SCRATCH, ignore_errors=True)
    sys.exit(0 if all(checks) else 1)


if __name__ == "__main__":
    main()
