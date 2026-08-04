#!/usr/bin/env python
"""Paper Radar - Feishu cloud-doc integration.

Imports the weekly markdown report into a Feishu Drive folder as a native
docx cloud document (via the import-task API) and prints the document URL
as the LAST line of stdout.

Credentials deliberately live outside the repo and outside $HOME:
    /scratch/pf2m24/.secrets/feishu_app.json   (dir 700, file 600)
    {"app_id": "...", "app_secret": "...", "folder_token": "..."}

Usage:
    feishu_docs.py token-check
    feishu_docs.py upload --report reports/report_YYYY-MM-DD.md --title "Paper Radar 周报 YYYY-MM-DD"
"""

import argparse
import json
import os
import sys
import time
import uuid
import urllib.request

SECRETS_FILE = "/scratch/pf2m24/.secrets/feishu_app.json"
BASE = "https://open.feishu.cn/open-apis"


def load_secrets():
    with open(SECRETS_FILE, encoding="utf-8") as f:
        return json.load(f)


def request(method, url, token=None, payload=None, raw=None,
            content_type="application/json"):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if raw is not None:
        data = raw
        headers["Content-Type"] = content_type
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def get_token(cfg):
    r = request("POST", f"{BASE}/auth/v3/tenant_access_token/internal",
                payload={"app_id": cfg["app_id"], "app_secret": cfg["app_secret"]})
    if r.get("code") != 0:
        raise RuntimeError(f"tenant_access_token failed: {r}")
    return r["tenant_access_token"]


def upload_for_import(token, path, filename):
    """Upload the md file as import material (multipart by hand — stdlib only)."""
    boundary = uuid.uuid4().hex
    fields = {
        "file_name": filename,
        "parent_type": "ccm_import_open",
        "extra": json.dumps({"obj_type": "docx", "file_extension": "md"}),
        "size": str(os.path.getsize(path)),
    }
    body = b""
    for k, v in fields.items():
        body += (f"--{boundary}\r\n"
                 f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n').encode()
    with open(path, "rb") as f:
        content = f.read()
    body += (f"--{boundary}\r\n"
             f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
             f"Content-Type: text/markdown\r\n\r\n").encode() + content + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    r = request("POST", f"{BASE}/drive/v1/medias/upload_all", token=token, raw=body,
                content_type=f"multipart/form-data; boundary={boundary}")
    if r.get("code") != 0:
        raise RuntimeError(f"media upload failed: {r}")
    return r["data"]["file_token"]


def import_as_docx(token, file_token, filename, folder_token):
    r = request("POST", f"{BASE}/drive/v1/import_tasks", token=token, payload={
        "file_extension": "md",
        "file_token": file_token,
        "type": "docx",
        "file_name": filename,
        "point": {"mount_type": 1, "mount_key": folder_token},
    })
    if r.get("code") != 0:
        raise RuntimeError(f"import_tasks create failed: {r}")
    ticket = r["data"]["ticket"]

    # job_status: 0 = success, 1 = init, 2 = processing, anything else = failure
    for _ in range(60):
        time.sleep(2)
        q = request("GET", f"{BASE}/drive/v1/import_tasks/{ticket}", token=token)
        if q.get("code") != 0:
            raise RuntimeError(f"import_tasks query failed: {q}")
        result = q["data"]["result"]
        status = result.get("job_status")
        if status == 0:
            url = result.get("url", "")
            if not url and result.get("token"):
                url = f"https://open.feishu.cn/docx/{result['token']}"
            return url
        if status not in (1, 2):
            raise RuntimeError(f"import failed (job_status={status}): {result}")
    raise RuntimeError("import task timed out")


def main():
    parser = argparse.ArgumentParser(description="Feishu cloud-doc upload")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("token-check")
    up = sub.add_parser("upload")
    up.add_argument("--report", required=True, help="Path to the markdown report")
    up.add_argument("--title", default=None, help="Document title (default: file stem)")
    args = parser.parse_args()

    cfg = load_secrets()
    token = get_token(cfg)

    if args.cmd == "token-check":
        print("feishu app token OK")
        return

    title = args.title or os.path.splitext(os.path.basename(args.report))[0]
    file_token = upload_for_import(token, args.report, f"{title}.md")
    print(f"uploaded material: {file_token}", file=sys.stderr)
    url = import_as_docx(token, file_token, title, cfg["folder_token"])
    # URL is the contract with run_radar.sh: LAST line of stdout
    print(url)


if __name__ == "__main__":
    main()
