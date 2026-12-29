#!/usr/bin/env python3
"""Museの声（speakerId 900001）を文ごとに生成してキャッシュする。

生成は Muse 標準の tts（既定の声＝自分のアシスタントの声、日本語）。
文ごとに最大8並列で生成し、cache/ に他の話者と同じ形のWAVで保存する。
"""
import argparse
import json
import shutil
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from precache import CACHE, cache_path, chat_slug, load_state, muse_voice_file, split_speech_chunks  # noqa: E402

SPEAKER_ID = 900001
MAX_WORKERS = 8


def synthesize(chunk, out):
    """文を生成して out へ置き、実際に使われた声の識別子を返す。"""
    t0 = time.time()
    tmp = out.with_name(f"{out.stem}.{os.getpid()}.{threading.get_ident()}.tmp.wav")
    try:
        with tempfile.TemporaryDirectory() as td:
            mp3 = pathlib.Path(td) / "chunk.mp3"
            r = subprocess.run(
                ["/opt/hatch/bin/tts", "speak", "--language", "ja",
                 "--output", str(mp3), "--text-stdin"],
                input=chunk.encode("utf-8"), check=True, capture_output=True)
            voice = json.loads(r.stdout.decode()).get("voice") or "muse-voice"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(mp3),
                 "-ac", "1", "-ar", "24000", str(tmp)],
                check=True)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"generated speaker{SPEAKER_ID} {time.time()-t0:.2f}s")
    return voice


def gen_one(chunk, voice):
    # 控えは同じ会話・同じ声・同じ文のときだけ使う。
    path = cache_path(SPEAKER_ID, 1.0, chunk, voice=voice)
    if path.exists():
        print(f"cache hit speaker{SPEAKER_ID}")
        return
    synthesize(chunk, path)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--text-file", type=pathlib.Path, required=True)
    args = ap.parse_args()

    state = load_state()
    fixed = state.get("fixedSpeaker")
    if isinstance(fixed, str):
        print(f"fixed speaker {fixed} is webspeech, skip")
        return
    selected = fixed if isinstance(fixed, int) else state.get("speakerId")
    if selected != SPEAKER_ID:
        print(f"selected speaker {selected} is not muse voice, skip")
        return

    CACHE.mkdir(exist_ok=True)
    text = args.text_file.read_text(encoding="utf-8").strip()
    # 同じ文の重複生成と同時書き込み衝突を避けるため、ユニークな文だけ生成する。
    unique = list(dict.fromkeys(split_speech_chunks(text)))
    if not unique:
        return
    # 最初の一文は控えを使わず生成し、返り値で今の声を確かめる。
    # 声が変わっていれば、残りも古い声の控えを使わない。
    with tempfile.TemporaryDirectory() as td:
        first_wav = pathlib.Path(td) / "first.wav"
        voice = synthesize(unique[0], first_wav)
        muse_voice_file(chat_slug()).write_text(voice, encoding="utf-8")
        shutil.move(str(first_wav),
                    str(cache_path(SPEAKER_ID, 1.0, unique[0], voice=voice)))
    rest = unique[1:]
    if rest:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            list(ex.map(lambda c: gen_one(c, voice), rest))


if __name__ == "__main__":
    main()
