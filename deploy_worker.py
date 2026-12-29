#!/usr/bin/env python3
"""ストリーミング版Worker（worker.js）を既存の公開口へ登録する。

既存基盤を共用する: Worker `speaker-mouth`、KV名前空間 `speaker-mouth`、
ルート `<自分のドメイン>/voice/*`。ルートは作り直さず、衝突があれば止まる。
既存のルートや他のWorkerには触らない。
資格情報はコネクタ custom.cf-deploy の代理値経由。本物の鍵は扱わない。
戻し方: 試作側（speaker-mouth/worker.js）の内容を同じ手順で登録し直す。
"""
import json
import os
import sys
import urllib.error
import urllib.request

try:
    sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
    from dynamic_credentials import add_surrogate_to_request, read_json_response
except ImportError:
    add_surrogate_to_request = None

    def read_json_response(resp):
        return json.loads(resp.read().decode("utf-8"))

ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "")
ZONE_ID = os.environ.get("CF_ZONE_ID", "")
SCRIPT_NAME = "speaker-mouth"
# 既知の設定値。一覧取得で探さない（KV list操作は廃止）。
KV_NAMESPACE_ID = os.environ.get("CF_KV_NAMESPACE_ID", "")
ROUTE_PATTERN = os.environ.get("MOUTH_ROUTE_PATTERN", "")
HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://api.cloudflare.com/client/v4"



def _authorize(req):
    """Cloudflare APIの認証。環境変数 CF_API_TOKEN があればそれを使い、
    無ければコネクタ custom.cf-deploy の代理値を使う。"""
    token = os.environ.get("CF_API_TOKEN", "")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    elif add_surrogate_to_request is not None:
        add_surrogate_to_request(req, "custom.cf-deploy",
                                 allowed_hosts=["api.cloudflare.com"])
    else:
        raise SystemExit(
            "Cloudflareの認証がありません。環境変数 CF_API_TOKEN に"
            "APIトークンを示してください（SETUP.md参照）")


def call(method, path, body=None, content_type="application/json", timeout=180):
    data = body
    if isinstance(body, (dict, list)):
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(API + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", content_type)
    _authorize(req)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, read_json_response(resp)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:1000]}


def main() -> int:
    # ルートは作り直さない。一覧取得にも頼らない（list操作は廃止）。
    print("route (unchanged):", ROUTE_PATTERN, "->", SCRIPT_NAME)
    ns_id = KV_NAMESPACE_ID
    print("kv namespace:", ns_id)

    # 空インデックス・チャンク・合図用のDurable Object（強い整合性）が既に束縛されているか見る。
    # 無ければ初回移行で作り、有れば移行を再適用しない。
    status, resp = call(
        "GET", f"/accounts/{ACCOUNT_ID}/workers/scripts/{SCRIPT_NAME}/settings")
    bindings_now = []
    if status == 200 and resp.get("success"):
        bindings_now = (resp.get("result") or {}).get("bindings") or []
    if status != 200:
        # 設定が読めないまま初回移行を試みると、既存のDOと食い違って弾かれる。
        print("settings read failed:", status)
        return 1
    has_do = any(b.get("name") == "MOUTH_DO" for b in bindings_now)
    print("durable object binding:", "あり" if has_do else "なし（初回移行）")

    worker_js = open(os.path.join(HERE, "worker.js"), "rb").read()
    bindings = [
        {"type": "kv_namespace", "name": "KV", "namespace_id": ns_id},
        {"type": "durable_object_namespace", "name": "MOUTH_DO",
         "class_name": "MouthDO"},
    ]
    # 受け手（WebSocket）の合言葉。手元の data/ にだけ置き、出力しない。
    secret_path = os.path.join(HERE, "data", "receiver-secret.txt")
    if os.path.exists(secret_path):
        with open(secret_path, encoding="utf-8") as f:
            bindings.append({
                "type": "secret_text",
                "name": "RECEIVER_SECRET",
                "text": f.read().strip(),
            })
        print("receiver secret binding: あり")
    else:
        print("receiver secret binding: なし（data/receiver-secret.txt が無い）")
    metadata = {
        "main_module": "worker.js",
        "compatibility_date": "2025-01-01",
        "bindings": bindings,
    }
    if not has_do:
        metadata["migrations"] = {
            "new_tag": "v1",
            "new_sqlite_classes": ["MouthDO"],
        }
    boundary = "----speakermouthsignal01"
    body = b"".join([
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"metadata\"\r\n"
        "Content-Type: application/json\r\n\r\n".encode(),
        json.dumps(metadata).encode(),
        b"\r\n",
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"worker.js\"; "
        "filename=\"worker.js\"\r\nContent-Type: application/javascript+module\r\n\r\n".encode(),
        worker_js,
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])
    status, resp = call("PUT", f"/accounts/{ACCOUNT_ID}/workers/scripts/{SCRIPT_NAME}",
                        body=body, content_type=f"multipart/form-data; boundary={boundary}")
    print("script upload:", status)
    if status != 200 or not resp.get("success"):
        print(json.dumps(resp, ensure_ascii=False)[:500])
        return 1
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
