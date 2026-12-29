#!/usr/bin/env python3
"""常駐エンジンへの依頼口。

毎度起こさない。ping して応答があればそのまま使い回し、
止まっている時だけ engine_daemon.py を起こして応答を待つ。
同時起動はロックで1つに絞る。
"""
import fcntl
import os
import json
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SOCK = DATA / "engine.sock"
def chibi_python():
    # CHIBI_PYTHON → 直下の .venv/bin/python → 起動時のPython の順で選ぶ。
    venv_py = ROOT / ".venv/bin/python"
    return (os.environ.get("CHIBI_PYTHON")
            or (str(venv_py) if venv_py.exists() else sys.executable))


def _ask(req, timeout=300):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(SOCK))
        s.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    return json.loads(data.decode("utf-8"))


def ping(timeout=3):
    try:
        resp = _ask({"type": "ping"}, timeout=timeout)
        return resp if resp.get("ok") else None
    except socket.timeout:
        # 繋がったのに返事が遅いのは、合成中で忙しいだけ。
        # 死んだと誤判定して係を増やさない（並列生成で実証）。
        return {"ok": True, "busy": True}
    except Exception:
        return None


def ensure_engine(wait_seconds=120):
    """動いていれば使い回し、止まっている時だけ起こす。"""
    status = ping()
    if status:
        return status
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / "engine-start.lock", "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        status = ping()  # ロック待ちの間に誰かが起こしたかもしれない
        if status:
            return status
        try:
            SOCK.unlink()  # 止まった係の残り
        except FileNotFoundError:
            pass
        python = chibi_python()
        log = open(DATA / "engine.log", "ab")
        subprocess.Popen(
            [python, str(ROOT / "engine_daemon.py")],
            cwd=str(ROOT), stdin=subprocess.DEVNULL,
            stdout=log, stderr=log, start_new_session=True)
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            status = ping()
            if status:
                print(f"engine daemon started pid={status.get('pid')}",
                      flush=True)
                return status
            time.sleep(0.3)
    raise SystemExit("エンジン係が起きませんでした（data/engine.log 参照）")


def synthesize(speaker, text, out):
    ensure_engine()
    resp = _ask({"type": "synth", "speaker": speaker, "text": text,
                 "out": str(out)})
    if not resp.get("ok"):
        raise SystemExit(f"生成失敗 speaker{speaker}: {resp.get('error')}")
    return resp


if __name__ == "__main__":
    print(ensure_engine())
