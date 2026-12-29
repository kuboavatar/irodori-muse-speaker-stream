#!/usr/bin/env python3
"""chibiも文ごと先行キャッシュ（WASMなし、Python直接合成）。

chibi-tts-serverのvenvで実行する:
    .venv/bin/python precache_chibi.py --text-file reply.txt
speakerId 350000=mio / 350001=yamato（SAPI for Irodoriのchibiオフセット）で
cache/ に保存する。エンジンは毎度起こさず、止まっている時だけ起こして使い回す。
"""
import argparse
import hashlib
import io
import json
import pathlib
import sys
import time
import wave

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from precache import CACHE, cache_path, load_state, split_speech_chunks  # noqa: E402

import os
_ROOT = pathlib.Path(__file__).resolve().parent
CHIBI_DIR = pathlib.Path(os.environ.get("SPEAKER_DIST",
    _ROOT if (_ROOT / "voices").exists() else _ROOT.parent / "mini-player-dist"))
VOICES = {350000: "mio", 350001: "yamato"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--text-file", type=pathlib.Path, required=True,
                    action="append",
                    help="複数渡すと各ファイルを1文として、モデル読み込み1回で生成する")
    ap.add_argument("--speaker", type=int, help="生成する話者（省略時は状態の選択）")
    args = ap.parse_args()

    CACHE.mkdir(exist_ok=True)
    if len(args.text_file) == 1:
        text = args.text_file[0].read_text(encoding="utf-8").strip()
        chunks = split_speech_chunks(text)
    else:
        # 複数ファイルは各1文そのまま（文の区切りを変えない）。
        chunks = [p.read_text(encoding="utf-8").strip()
                  for p in args.text_file]
    # 生成するのは選択中の話者だけ。全話者分は作らない。
    selected = args.speaker if args.speaker is not None else load_state().get("speakerId")
    if selected not in VOICES:
        print(f"selected speaker {selected} is not chibi, skip")
        return
    todo = [(selected, i, c) for i, c in enumerate(chunks)
            if not cache_path(selected, 1.0, c).exists()]
    if not todo:
        print("all cached")
        return
    # 常駐エンジンへ依頼する。モデル読み込みは係が初回だけ行い、以後使い回す。
    import engine_client
    for sp, i, c in todo:
        t0 = time.time()
        engine_client.synthesize(sp, c, cache_path(sp, 1.0, c))
        print(f"generated chunk{i} {VOICES[sp]} {time.time()-t0:.2f}s")


if __name__ == "__main__":
    main()
