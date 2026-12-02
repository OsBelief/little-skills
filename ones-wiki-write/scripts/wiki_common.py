"""ONES 协同编辑器（ShareDB over WebSocket）访问的公共部分。令牌只放内存和数据目录，任何打印先经过 mask()。

环境变量（source ones_env.sh 设置）：ONES_TOKEN、ONES_USER_UUID、ONES_PAGE（必填——没有默认页面，免得写错页）；
可选 ONES_TEAM（默认 AQzvsooq）、ONES_REF（文档 id，不设就从页面详情取）、ONES_WIKI_DIR（数据目录，默认 /tmp/ones-wiki-<page>）。

连通性自检：python3 -I -B $SKILL/scripts/wiki_common.py
"""
import base64
import json
import os
import random
import re
import string
import sys
import urllib.parse

import requests
import urllib3

urllib3.disable_warnings()
HOST = os.environ.get("ONES_HOST", "https://nones.xylink.com").rstrip("/")
TEAM = os.environ.get("ONES_TEAM", "AQzvsooq")
PAGE = os.environ.get("ONES_PAGE") or sys.exit("缺少 ONES_PAGE：先 source ones_env.sh <page_uuid>")
DATA = os.environ.get("ONES_WIKI_DIR") or f"/tmp/ones-wiki-{PAGE}"
BASE = f"{HOST}/wiki/api/wiki/editor"          # 编辑器 SDK 的 apiServer() 基址
AUTH_HDR = "x-live-editor-token"
BASEURL_HDR = "x-live-editor-base-url"


def b64url(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def mask(obj):
    """打码后再输出：24 位以上的长串（令牌、签名）和本人用户 id（只有 8 位，长串规则罩不住）。"""
    me = os.environ.get("ONES_USER_UUID", "")
    if isinstance(obj, str):
        if me and len(me) >= 4:
            obj = obj.replace(me, "<user>")
        return re.sub(r"[A-Za-z0-9_\-]{24,}", lambda m: m.group(0)[:3] + "…<masked>", obj)
    if isinstance(obj, list):
        return [mask(x) for x in obj]
    if isinstance(obj, dict):
        return {k: mask(v) for k, v in obj.items()}
    return obj


def show(title, obj, limit=3000):
    text = json.dumps(mask(obj), ensure_ascii=False)
    print(f"--- {title}: {text[:limit]}{'…' if len(text) > limit else ''}")


def ones_headers():
    for k in ("ONES_TOKEN", "ONES_USER_UUID"):
        if not os.environ.get(k):
            sys.exit(f"缺少 {k}：先 source ones_env.sh")
    return {"ones-auth-token": os.environ["ONES_TOKEN"], "ones-user-id": os.environ["ONES_USER_UUID"]}


def page_info():
    """页面详情。协同编辑器页的标志是 ref_type == 6，文档 id 是 ref_uuid。"""
    r = requests.get(f"{HOST}/wiki/api/wiki/team/{TEAM}/page/{PAGE}", headers=ones_headers(), verify=False, timeout=30)
    r.raise_for_status()
    return r.json()


_REF = None


def ref():
    """文档 id（ref_uuid）：ONES_REF 优先，否则从页面详情取，并确认这确实是协同编辑器页。"""
    global _REF
    if _REF is None:
        if os.environ.get("ONES_REF"):
            _REF = os.environ["ONES_REF"]
        else:
            info = page_info()
            if info.get("ref_type") != 6:
                sys.exit(f"这个页面不是协同编辑器页（ref_type={info.get('ref_type')}）：旧版页面走 ones skill 的草稿三步流程")
            _REF = info["ref_uuid"]
    return _REF


def doc_url():
    """WebSocket 地址（https 换成 wss），也是编辑器 REST 的基址。"""
    return f"{BASE}/{TEAM}/{ref()}"


def ws_url():
    return re.sub(r"^http", "ws", doc_url())


def editor_headers(token):
    """编辑器 REST（历史版本、资源上传等）要带的两个头。"""
    return {AUTH_HDR: token, BASEURL_HDR: b64url(doc_url())}


def fetch_token(action="edit"):
    """向 ONES 申请页面令牌（edit / view 各一个，几小时后过期）。只写进数据目录，权限 600。"""
    r = requests.get(f"{HOST}/wiki/api/wiki/team/{TEAM}/online_page/{PAGE}/token", params={"action": action},
                     headers=ones_headers(), verify=False, timeout=30)
    r.raise_for_status()
    tok = r.json()["token"]
    os.makedirs(DATA, mode=0o700, exist_ok=True)
    path = os.path.join(DATA, f"token.{action}.json")
    json.dump({"token": tok}, open(path, "w"))
    os.chmod(path, 0o600)
    return tok


def editor_token(action="edit"):
    """取页面令牌：数据目录里有就用，没有才申请。过期（握手回 err 1001）时调 fetch_token 重新申请。"""
    path = os.path.join(DATA, f"token.{action}.json")
    if os.path.exists(path):
        tok = json.load(open(path)).get("token")
        if tok:
            return tok
    return fetch_token(action)


def editor_get(token, path, params=None):
    """编辑器的只读 REST（历史版本、历史 op、资源）。"""
    r = requests.get(f"{doc_url()}{path}", params=params, headers=editor_headers(token), verify=False, timeout=120)
    r.raise_for_status()
    return r.json()


def _view_request(path, params=None):
    """用查看令牌发 GET。令牌过期在 REST 上是 403（握手才是 err 1001），所以 403 时重新申请一次。"""
    url = f"{doc_url()}{path}"
    r = requests.get(url, params=params, headers=editor_headers(editor_token("view")), verify=False, timeout=120)
    if r.status_code == 403:
        r = requests.get(url, params=params, headers=editor_headers(fetch_token("view")), verify=False, timeout=120)
    return r


def view_get(path, params=None):
    """用查看令牌调编辑器的只读 REST（历史版本、历史 op）；令牌过期会自己续。"""
    r = _view_request(path, params)
    r.raise_for_status()
    return r.json()


def fetch_image(src):
    """读页面上已上传的图片（embedData.src），返回图片字节。缩略图上常有坐标格里没有的信息，比如窗口编号。"""
    r = _view_request("/resources/" + urllib.parse.quote(src, safe=""))
    r.raise_for_status()
    return r.content


def rest_content():
    """阅读视图正文（已发布内容），返回解析后的 JSON。"""
    r = requests.get(f"{HOST}/wiki/api/wiki/team/{TEAM}/online_page/{PAGE}/content",
                     headers=ones_headers(), verify=False, timeout=60)
    r.raise_for_status()
    return json.loads(r.json()["content"])


def new_client_id():
    """照编辑器的握手：一个字母 + 8 位随机串。"""
    letters = string.ascii_lowercase + string.ascii_uppercase
    alphabet = "1234567890abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_"
    return random.choice(letters) + "".join(random.choice(alphabet) for _ in range(8))


if __name__ == "__main__":
    tok = editor_token("view")
    r = requests.get(f"{doc_url()}/auth", headers=editor_headers(tok), verify=False, timeout=30)
    print(f"页面 {PAGE} 文档 {ref()}  auth 状态 {r.status_code}")
    if r.ok:
        show("auth", r.json())
    else:
        print(mask(r.text[:500]))
