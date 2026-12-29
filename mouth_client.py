#!/usr/bin/env python3
"""恒久アドレス、空インデックス、チャンク追加の部品。

最初に話者・モード・文ごとの恒久アドレスだけを送る。
空インデックスには音声バイト列を含めない（0MB）。
選択した話者だけが生成され、MP3はバイトチャンクで
同じ恒久アドレスへ足されていく。

住所: https://<自分のドメイン>/voice/<カードID>/<話者ID>/<モード>/<文番号>.cache?t=<聞く合言葉>
KVへ置くのは認証記録だけ。音声・合図・状態はDurable Objectへ置く。
KV list操作は廃止する。名前空間IDは既知の設定値を持ち、
一覧取得で探さない。
聞く合言葉と書き込み合言葉は別々に発行し、ハッシュだけをKVへ置く。
書き込み合言葉はカードへ渡さず、manifestにだけ置く。
資格情報はコネクタ custom.cf-deploy の代理値経由。本物の鍵は扱わない。
"""
import hashlib
import json
import os
import re
import secrets
import sys
import time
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
# 既知の設定値。一覧取得で探さない（KV list操作は廃止）。
KV_NAMESPACE_ID = os.environ.get("CF_KV_NAMESPACE_ID", "")
API = "https://api.cloudflare.com/client/v4"
BASE = os.environ.get("MOUTH_BASE_URL", "").rstrip("/")
DEFAULT_TTL = 12 * 60 * 60
SPEAKERS = (0, 10, 350000, 350001, 900001)  # 900001=Museの声（任意）
MODES = ("full", "summary")
CHUNK_BYTES = 16 * 1024

CARD_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")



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


def _call(method, path, body=None, timeout=120):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    _authorize(req)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, read_json_response(resp)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            # 無料枠上限。叩き続けない。呼び出し側は止まること。
            raise SystemExit("rate limited: 429 (無料枠上限。止める)")
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:1000]}


def _check(card_id, speaker=None, mode=None, num=None):
    if not CARD_ID_RE.fullmatch(card_id):
        raise SystemExit("カードIDは英数字・ハイフン・アンダースコアのみ")
    if speaker is not None and speaker not in SPEAKERS:
        raise SystemExit(f"話者IDが不正: {speaker}")
    if mode is not None and mode not in MODES:
        raise SystemExit(f"モードが不正: {mode}")
    if num is not None and (not isinstance(num, int) or num < 1):
        raise SystemExit("文番号は1以上の整数")


def _put_auth(card_id, token, write_token, ttl_seconds):
    exp = int(time.time()) + int(ttl_seconds)
    auth = {
        "hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
        "writeHash": hashlib.sha256(write_token.encode("utf-8")).hexdigest(),
        "exp": exp,
    }
    # KVへ書くのは認証記録だけ。音声はKVへ書かない。
    status, resp = _call(
        "PUT",
        f"/accounts/{ACCOUNT_ID}/storage/kv/namespaces/"
        f"{KV_NAMESPACE_ID}/values/auth/{card_id}"
        f"?expiration_ttl={int(ttl_seconds)}",
        auth)
    if status != 200 or not resp.get("success"):
        raise SystemExit(f"auth put failed: {status}")
    return exp


def new_card_id():
    return "ms-" + secrets.token_urlsafe(12).replace("-", "_")


def issue(card_id, ttl_seconds=DEFAULT_TTL):
    """聞く／書き込み合言葉を発行し、(聞く, 書き込み, 期限) を返す。"""
    _check(card_id)
    token = secrets.token_urlsafe(24)
    write_token = secrets.token_urlsafe(24)
    exp = _put_auth(card_id, token, write_token, ttl_seconds)
    return token, write_token, exp


def reissue_same(card_id, token, write_token, ttl_seconds=DEFAULT_TTL):
    """同じ合言葉のまま期限だけ延ばす。恒久アドレスは変わらない。"""
    _check(card_id)
    return _put_auth(card_id, token, write_token, ttl_seconds)


def sentence_url(card_id, speaker, mode, num, token):
    _check(card_id, speaker, mode, num)
    return f"{BASE}/{card_id}/{speaker}/{mode}/{num}.cache?t={token}"


def status_url(card_id, speaker, mode, num, token):
    _check(card_id, speaker, mode, num)
    return f"{BASE}/{card_id}/{speaker}/{mode}/{num}.status.cache?t={token}"


def audio_index(card_id, token, counts):
    """話者・モード・文ごとの恒久アドレスだけ。音声は含めない。"""
    _check(card_id)
    return {
        str(speaker): {
            mode: [sentence_url(card_id, speaker, mode, num, token)
                   for num in range(1, counts[mode] + 1)]
            for mode in MODES
        }
        for speaker in SPEAKERS
    }


def _public_request(method, url, body=None, headers=None, timeout=30):
    last = None
    for attempt in range(6):
        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("User-Agent", "Mozilla/5.0 (speaker-mouth backend)")
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise SystemExit("rate limited: 429 (無料枠上限。止める)")
            return e.code, e.read(), e.headers
        except Exception as e:
            # 一時的な接続切れだけ再試行する。チャンク追加は同じ順番の
            # 再送を受け付けるため、二重に足されない。
            last = e
            if attempt < 5:
                time.sleep(0.5 * (attempt + 1))
    raise SystemExit(f"public request failed: {last!r}")

def register_index(card_id, write_token, counts, exp):
    """空インデックスを登録する。音声バイト列は送らない。"""
    _check(card_id)
    body = json.dumps({
        "speakers": list(SPEAKERS),
        "counts": {mode: int(counts[mode]) for mode in MODES},
        "exp": int(exp),
    }).encode("utf-8")
    status, raw, _ = _public_request(
        "PUT", f"{BASE}/{card_id}/index.cache", body=body,
        headers={
            "Authorization": f"Bearer {write_token}",
            "Content-Type": "application/json",
        })
    if status != 200:
        raise SystemExit(f"index register failed: {status} {raw[:200]!r}")
    return json.loads(raw.decode("utf-8"))


def put_chunk(card_id, speaker, mode, num, write_token,
              chunk_index, data, final=False, reset=False):
    """MP3の続きを恒久アドレスへ足す。"""
    _check(card_id, speaker, mode, num)
    if not data:
        raise SystemExit("空のチャンク")
    url = f"{BASE}/{card_id}/{speaker}/{mode}/{num}.cache"
    status, raw, _ = _public_request(
        "PUT", url, body=data,
        headers={
            "Authorization": f"Bearer {write_token}",
            "Content-Type": "audio/mpeg",
            "X-Mouth-Chunk": str(int(chunk_index)),
            "X-Mouth-Final": "1" if final else "0",
            "X-Mouth-Reset": "1" if reset else "0",
        })
    if status != 200:
        raise SystemExit(
            f"chunk put failed: {status} {raw[:200]!r} "
            f"speaker={speaker} mode={mode} num={num} chunk={chunk_index}")
    return json.loads(raw.decode("utf-8"))


def put_sentence_chunks(card_id, speaker, mode, num, write_token, mp3_bytes,
                        chunk_bytes=CHUNK_BYTES, reset=True):
    """1文のMP3をバイトチャンクで足し、最後で完了にする。"""
    if not mp3_bytes:
        raise SystemExit("空の音声")
    pieces = [mp3_bytes[i:i + chunk_bytes]
              for i in range(0, len(mp3_bytes), chunk_bytes)]
    result = None
    for i, piece in enumerate(pieces):
        result = put_chunk(
            card_id, speaker, mode, num, write_token, i, piece,
            final=(i == len(pieces) - 1), reset=(reset and i == 0))
    return result


def sentence_state(card_id, speaker, mode, num, token):
    """文の状態。complete のときだけ status が200になる。"""
    # 本文（無音MP3）は読まない。状態とバイト数はヘッダーで受ける。
    status, _raw, headers = _public_request(
        "HEAD", status_url(card_id, speaker, mode, num, token))
    return {
        "status": status,
        "state": headers.get("X-Mouth-State"),
        "bytes": int(headers.get("X-Mouth-Bytes") or 0),
        "chunks": int(headers.get("X-Mouth-Chunks") or 0),
    }


def is_complete(card_id, speaker, mode, num, token):
    return sentence_state(card_id, speaker, mode, num, token)["status"] == 200


def get_request(card_id, token):
    """カードの合図記録を読む。無ければ None。一覧取得は使わない。"""
    _check(card_id)
    status, raw, _ = _public_request(
        "GET", f"{BASE}/{card_id}/request.cache?t={token}")
    if status != 200:
        return None
    try:
        record = json.loads(raw.decode("utf-8")).get("request")
    except Exception:
        return None
    if not record:
        return None
    record["cardId"] = card_id
    return record
