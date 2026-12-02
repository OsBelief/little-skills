"""把图片上传到协同编辑器的资源库（只传文件，不改文档）。

用法：python3 -I -B $SKILL/scripts/wiki_upload.py <结果 json> <图片文件>... [--dry-run]
每个文件先按 sha256 查重，已存在就直接用返回的资源 id；否则 multipart 上传。--dry-run 只查重、不上传。
结果 json：{"<文件名（不带扩展名）>": {"file", "width", "height", "desc"}}，desc 是资源 id，给 jsonops.image_block 用。
只实测过 PNG。
"""
import base64
import hashlib
import io
import json
import mimetypes
import os
import sys

import requests
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wiki_common as c  # noqa: E402


def file_hash(data):
    return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")


def upload(token, path, dry_run):
    data = open(path, "rb").read()
    name, h = os.path.basename(path), file_hash(data)
    hdr = c.editor_headers(token)
    # 先查重：POST 到 /resources/{hash} 只做存在性检查，不创建资源
    r = requests.post(f"{c.doc_url()}/resources/{h}", json={"name": name, "size": len(data)}, headers=hdr, verify=False, timeout=60)
    body = r.json() if "json" in r.headers.get("content-type", "") else r.text[:200]
    print(f"  查重 {name}: {r.status_code} {json.dumps(c.mask(body), ensure_ascii=False)[:600]}")
    if r.ok and isinstance(body, list) and len(body) == 1:
        return body[0]
    if dry_run:
        return None
    r = requests.post(f"{c.doc_url()}/resources", data={"file-size": str(len(data)), "file-hash": h},
                      files={"file": (name, data, mimetypes.guess_type(name)[0] or "application/octet-stream")},
                      headers=hdr, verify=False, timeout=120)
    body = r.json() if "json" in r.headers.get("content-type", "") else r.text[:200]
    print(f"  上传 {name}: {r.status_code} {json.dumps(c.mask(body), ensure_ascii=False)[:800]}")
    r.raise_for_status()
    return body[0] if isinstance(body, list) else body


def main():
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    args = [a for a in args if a != "--dry-run"]
    if len(args) < 2:
        sys.exit(__doc__)
    out_path, files = args[0], args[1:]
    token = c.editor_token("edit")
    result = json.load(open(out_path)) if os.path.exists(out_path) else {}
    for path in files:
        key = os.path.splitext(os.path.basename(path))[0]
        if key in result:
            print(f"{key}: 已有结果，跳过")
            continue
        data = open(path, "rb").read()
        width, height = Image.open(io.BytesIO(data)).size
        desc = upload(token, path, dry_run)
        result[key] = {"file": path, "width": width, "height": height, "desc": desc}
        print(f"{key}: {width}x{height} -> {json.dumps(c.mask(desc), ensure_ascii=False)[:800]}")
        json.dump(result, open(out_path, "w"), ensure_ascii=False, indent=1)
    print(f"共 {len(result)} 条")


if __name__ == "__main__":
    main()
