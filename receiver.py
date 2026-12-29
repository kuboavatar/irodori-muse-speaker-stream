#!/usr/bin/env python3
"""合図の受け手。WorkerへWebSocketで繋いでおき、押し返された合図で
機械的に生成と配置を始める。見回り・定期取得はしない。

再生ボタンを押した合図がWorkerへ届くと、その場でここへ押し返される。
受けたら、エンジンが止まっていたら叩き起こして（生成経路の
ensure_engine）、その話者・モード分だけを文ごとに生成して足す。
判断はしない。完了済みの合図は何もしない。

使い方:
  python3 receiver.py
"""
import asyncio
import fcntl
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
if (ROOT / "vendor").exists():
    sys.path.insert(0, str(ROOT / "vendor"))
try:
    import websockets
except ImportError:
    raise SystemExit(
        "websockets がありません。SETUP.md の手順で入れてください"
        "（pip install -r requirements.txt）")

import mouth_client
from publish_reply import publish

HISTORY = ROOT / "history"
LOCK_PATH = ROOT / "data" / "receiver.lock"
SECRET_PATH = ROOT / "data" / "receiver-secret.txt"
VALID_SPEAKERS = {0, 10, 350000, 350001, 900001}
_processed = set()


def log(message):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def manifest_for(card_id):
    for path in sorted(HISTORY.glob("*/*.manifest.json")):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if manifest.get("cardId") == card_id:
            return path, manifest
    return None, None


def handle(item):
    card_id = item.get("cardId")
    speaker = item.get("speakerId")
    mode = item.get("mode")
    seq = item.get("seq")
    key = (card_id, seq)
    if key in _processed:
        return
    if speaker not in VALID_SPEAKERS or mode not in ("full", "summary"):
        log(f"不正な合図を捨てる {card_id} speaker={speaker} mode={mode}")
        _processed.add(key)
        return
    path, manifest = manifest_for(card_id)
    if path is None:
        log(f"manifestが無いカードの合図を捨てる {card_id}")
        _processed.add(key)
        return
    chunks = (manifest.get("chunks") or {}).get(mode) or []
    if chunks and all(
            mouth_client.is_complete(card_id, speaker, mode, num,
                                     manifest["token"])
            for num in range(1, len(chunks) + 1)):
        log(f"完了済みの合図 {card_id} speaker={speaker} mode={mode}")
        _processed.add(key)
        return
    log(f"合図を受けた {card_id} speaker={speaker} mode={mode} seq={seq}")
    t0 = time.time()
    try:
        result = publish(path, speaker=speaker, mode=mode)
    except Exception as e:
        log(f"生成・配置に失敗 {card_id} speaker={speaker} mode={mode}: {e!r}")
        _processed.add(key)
        return
    log(f"足した {card_id} speaker={speaker} mode={mode} "
        f"placed={result.get('placed')} elapsed={time.time() - t0:.1f}s")
    _processed.add(key)


async def run_once(url):
    async with websockets.connect(url, ping_interval=30,
                                  ping_timeout=20) as ws:
        log("Workerへ繋がった。合図を待つ")
        queue = asyncio.Queue()

        async def worker():
            while True:
                item = await queue.get()
                await asyncio.to_thread(handle, item)
                try:
                    await ws.send(json.dumps({"ack": {
                        "cardId": item.get("cardId"),
                        "seq": item.get("seq"),
                    }}))
                except Exception:
                    pass
                queue.task_done()

        task = asyncio.create_task(worker())
        try:
            async for message in ws:
                try:
                    item = json.loads(message)
                except Exception:
                    continue
                if isinstance(item, dict) and item.get("cardId"):
                    await queue.put(item)
        finally:
            task.cancel()


async def main_async():
    secret = SECRET_PATH.read_text(encoding="utf-8").strip()
    base = os.environ.get("MOUTH_BASE_URL", "").rstrip("/")
    url = base.replace("https://", "wss://", 1) + f"/receiver.cache?k={secret}"
    delay = 1.0
    while True:
        try:
            await run_once(url)
            log("接続が閉じた。繋ぎ直す")
            delay = 1.0
        except Exception as e:
            log(f"接続に失敗 {e!r}。{delay:.0f}秒後に繋ぎ直す")
        await asyncio.sleep(delay)
        delay = min(delay * 2, 30.0)


def main() -> int:
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_file = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("別の受け手が動いている。直列化のため終わる")
        return 1
    asyncio.run(main_async())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
