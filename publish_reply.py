#!/usr/bin/env python3
"""選択中の話者・モード分だけ生成して、恒久アドレスへ足す。

manifest を読み、指定された話者・モード
（省略時は初期選択）の分だけを文ごとに並列生成する。
生成できた文から、1文のMP3をバイトチャンクで恒久アドレスへ足す。
同じ文が複数回出てきても生成は一度だけ。
ロックを外しても全話者生成にはしない。
新方式では make_card.py が選択話者の全文・要約を生成・配置・埋め込み
まで済ませるため、こちらは話者変更時の生成と、配置の補完に使う。

生成は配布形準拠:
  サチコ／ホムペくん = precache_irodori.py（irodori-cpu通常版14ステップ）
  mio／yamato       = precache_chibi.py（chibi-tts、venv の Python）
  Museの声（900001）（/opt/hatch/bin/tts、任意の選択肢）
生成済みWAVは cache/ に残り、同じ会話・同じ話者・同じ文のときだけ再利用する。Museの声は最初の一文で今の声を確かめる。
MP3変換は ffmpeg、ビットレートは全文140文字以下で64k、超で32k。
速さはカード側の再生速度で変えるため、生成は等速。

使い方:
  python3 publish_reply.py --manifest history/<chat>/<履歴ID>-card.html.manifest.json
  python3 publish_reply.py --manifest <manifest> --speaker 10 --mode full
  python3 publish_reply.py --manifest <manifest> --mp3 <1文目.mp3> [--mp3 ...]
      （生成の代わりに既存MP3を足す。動作確認用）
"""
import argparse
import fcntl
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import engine_client
import mouth_client
from make_card import selected
from precache import cache_path, muse_voice_file

# 連続して依頼が来ても、生成・配置は1件ずつ順に回す。
# 同じmanifest・同じ文・同じキャッシュへの同時書き込みで競合しない。
PUBLISH_LOCK_PATH = ROOT / "data" / "publish.lock"

# 文ごとの並列生成の上限（通常版準拠）。常駐エンジン側に1件ずつの
# 鍵があるため、サチコ／ホムペくんは実質直列でもよい。
PARALLEL_LIMITS = {0: 2, 10: 2, 350000: 4, 350001: 4, 900001: 8}


def parallel_limit(speaker):
    return PARALLEL_LIMITS.get(speaker, 2)


def _atomic_write_json(path, data):
    tmp = Path(str(path) + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(path)


def generate_one(speaker, chunk, chat, voice=None, force=False):
    """1文だけ生成して cache/ にWAVを揃える。話者は引数で明示する。

    エンジンは毎度起こさない。常駐係が動いていれば使い回し、
    止まっている時だけ起こす（engine_client.ensure_engine）。
    控えは同じ会話・同じ話者・同じ文のときだけ使う。
    Museの声（900001）は最初の一文を force で生成して今の声を確かめ、
    返り値の声の識別子を返す。
    """
    path = cache_path(speaker, 1.0, chunk, voice=voice, conversation=chat)
    if path.exists() and not force:
        return voice
    if speaker == 900001:
        # Museの声。MP3で返るのでWAVへ直してキャッシュの形を揃える。
        # 並列生成で衝突しないよう、一時ファイルはスレッドごとに分ける。
        path.parent.mkdir(parents=True, exist_ok=True)
        tag = f"{os.getpid()}.{threading.get_ident()}"
        mp3 = path.with_name(path.stem + f".{tag}.muse.mp3")
        tmp_wav = path.with_name(path.stem + f".{tag}.tmp.wav")
        try:
            r = subprocess.run(["/opt/hatch/bin/tts", "speak", "--voice", "default",
                            "--language", "ja", "--output", str(mp3),
                            "--text-stdin"], input=chunk, text=True,
                           check=True, capture_output=True)
            voice = json.loads(r.stdout).get("voice") or "muse-voice"
            path = cache_path(speaker, 1.0, chunk, voice=voice, conversation=chat)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mp3),
                            "-ac", "1", "-ar", "24000", str(tmp_wav)], check=True)
            tmp_wav.replace(path)
        finally:
            mp3.unlink(missing_ok=True)
            tmp_wav.unlink(missing_ok=True)
        print(f"generated speaker{speaker} (Museの声)", flush=True)
        return voice
    resp = engine_client.synthesize(speaker, chunk, path)
    print(f"generated speaker{speaker} {resp.get('seconds')}s "
          f"(engine pid={resp.get('pid')})", flush=True)
    return voice


def to_mp3(speaker, chunk, bitrate, chat, voice=None):
    wav = cache_path(speaker, 1.0, chunk, voice=voice, conversation=chat)
    if not wav.exists():
        raise SystemExit(f"キャッシュ不足: speaker{speaker}「{chunk[:30]}…」")
    # 文と文の間を詰めるため、頭と末尾の無音は約50msだけ残す。
    # 生成音の無音（頭約150ms・末尾約255ms）が自動間隔に直列で
    # 重なると、聞こえる間が長くなる。
    # 詰めた版は名前を分け、詰める前のキャッシュと混ぜない。
    mp3 = wav.with_name(wav.stem + f".mouth{bitrate}ti.mp3")
    if not mp3.exists():
        trim = ("silenceremove=start_periods=1:start_threshold=-45dB:"
                "start_silence=0.05,areverse,"
                "silenceremove=start_periods=1:start_threshold=-45dB:"
                "start_silence=0.05,areverse")
        # 並列変換で同じ置き場を踏み合わないよう、一時名で作って移す。
        tmp = mp3.with_name(
            mp3.stem + f".{os.getpid()}.{threading.get_ident()}.tmp.mp3")
        try:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav),
                            "-af", trim, "-ac", "1", "-codec:a", "libmp3lame",
                            "-b:a", f"{bitrate}k", "-write_id3v1", "0",
                            "-id3v2_version", "0", str(tmp)], check=True)
            tmp.replace(mp3)
        finally:
            tmp.unlink(missing_ok=True)
    return mp3.read_bytes()


def publish(manifest_path, speaker=None, mode=None, mp3_paths=()):
    """manifest の話者・モード分を文ごとに生成して足す。

    戻り値には、文ごとのバイト数と、1文目が完了するまでの秒数を含む。
    選択されていない話者・モードは生成も配置もしない。
    連続依頼はロックで待ち行列にし、1件ずつ順に処理する。
    """
    PUBLISH_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(PUBLISH_LOCK_PATH, "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        return _publish_locked(manifest_path, speaker, mode, mp3_paths)


def _publish_locked(manifest_path, speaker=None, mode=None, mp3_paths=()):
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if speaker is None or mode is None:
        init_speaker, init_mode = selected(manifest.get("state") or {})
        speaker = init_speaker if speaker is None else speaker
        mode = init_mode if mode is None else mode
    if speaker is None:
        print("WebSpeech Lock。生成はしない。")
        return {"speakerId": None, "mode": mode, "placed": []}
    if not manifest.get("writeToken"):
        raise SystemExit("manifestに書き込み合言葉が無い（旧形のカード）")
    chunks = manifest["chunks"][mode]
    ttl = manifest.get("ttl") or mouth_client.DEFAULT_TTL

    # 同じ合言葉のまま期限を延ばす。期限に余裕があるときはKVへ書かない。
    if (manifest.get("exp") or 0) - time.time() < ttl // 2:
        manifest["exp"] = mouth_client.reissue_same(
            manifest["cardId"], manifest["token"],
            manifest["writeToken"], ttl)
        counts = manifest.get("counts") or {
            m: len(manifest["chunks"][m]) for m in mouth_client.MODES}
        mouth_client.register_index(
            manifest["cardId"], manifest["writeToken"], counts,
            manifest["exp"])

    bitrate = 64 if len(manifest.get("text") or "") <= 140 else 32
    placed_by_num = {}
    first_ready_seconds = None
    started = time.time()
    generated = manifest.setdefault("generated", {})
    key = f"{speaker}|{mode}"
    done_nums = set(generated.get(key) or [])
    manifest_lock = threading.Lock()

    def record_done(num, size, note):
        nonlocal first_ready_seconds
        with manifest_lock:
            placed_by_num[num] = size
            done_nums.add(num)
            generated[key] = sorted(done_nums)
            manifest["prepared"] = {"speakerId": speaker, "mode": mode}
            _atomic_write_json(manifest_path, manifest)
            if num == 1 and first_ready_seconds is None:
                first_ready_seconds = time.time() - started
        print(note, flush=True)

    pending = []  # (文番号, 文) まだ配置が要るもの
    for num, chunk in enumerate(chunks, start=1):
        if mp3_paths:
            if num > len(mp3_paths):
                break
            pending.append((num, chunk))
            continue
        state = mouth_client.sentence_state(
            manifest["cardId"], speaker, mode, num, manifest["token"])
        if state["status"] == 200:
            # 既に完了している文は作り直さない（連続依頼の二重生成防止）。
            record_done(num, state["bytes"],
                        f"speaker{speaker} {mode} {num}/{len(chunks)}文目は"
                        f"完了済み（{state['bytes']} bytes）")
        else:
            pending.append((num, chunk))

    if pending:
        chat = manifest.get("chat") or "default"
        voice = None
        if speaker == 900001 and not mp3_paths:
            # 最初の一文は控えを使わず生成し、今の声を確かめる。
            voice = generate_one(speaker, pending[0][1], chat, force=True)
            muse_voice_file(chat).parent.mkdir(parents=True, exist_ok=True)
            muse_voice_file(chat).write_text(voice, encoding="utf-8")

        def make_payload(chunk):
            generate_one(speaker, chunk, chat, voice=voice)
            return to_mp3(speaker, chunk, bitrate, chat, voice=voice)

        # 同じ文の生成は一度だけ。生成と配置は別の並列枠で回し、
        # 生成できた文から順に置く。
        limit = parallel_limit(speaker)
        with ThreadPoolExecutor(max_workers=limit) as gen_pool, \
                ThreadPoolExecutor(max_workers=limit) as put_pool:
            payload_futures = {}
            if not mp3_paths:
                for _num, chunk in pending:
                    if chunk not in payload_futures:
                        payload_futures[chunk] = gen_pool.submit(
                            make_payload, chunk)

            def place(num, chunk):
                if mp3_paths:
                    payload = Path(mp3_paths[num - 1]).read_bytes()
                else:
                    payload = payload_futures[chunk].result()
                result = mouth_client.put_sentence_chunks(
                    manifest["cardId"], speaker, mode, num,
                    manifest["writeToken"], payload)
                record_done(
                    num, len(payload),
                    f"speaker{speaker} {mode} {num}/{len(chunks)}文目を足した"
                    f"（{len(payload)} bytes, chunks={result.get('chunks')}, "
                    f"state={result.get('state')}）")

            futures = [put_pool.submit(place, num, chunk)
                       for num, chunk in pending]
            for fut in futures:
                fut.result()  # 失敗はここで表に出す
    return {
        "speakerId": speaker,
        "mode": mode,
        "placed": [placed_by_num[num] for num in sorted(placed_by_num)],
        "firstReadySeconds": first_ready_seconds,
        "elapsedSeconds": time.time() - started,
    }

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--speaker", type=int, help="この話者分だけ生成する")
    ap.add_argument("--mode", choices=("full", "summary"))
    ap.add_argument("--mp3", action="append", default=[],
                    help="生成の代わりに足すMP3（動作確認用）")
    args = ap.parse_args()
    result = publish(args.manifest, args.speaker, args.mode, args.mp3)
    print("published:", result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
