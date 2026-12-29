#!/usr/bin/env python3
"""サチコ／ホムペを文ごと先行キャッシュ（常駐エンジン経由）。

エンジンは毎度起こさない。止まっている時だけ起こして使い回す。

    python3 precache_irodori.py --text-file reply.txt
speakerId 0=サチコ / 10=ホムペくん、14ステップ、cache/ に保存。
"""
import argparse
import glob
import json
import os
import pathlib
import subprocess
import time

from precache import cache_path, load_state, split_speech_chunks

ROOT = pathlib.Path(__file__).resolve().parent
DIST = pathlib.Path(os.environ.get("SPEAKER_DIST",
    ROOT if (ROOT / "voices").exists() else ROOT.parent / "mini-player-dist"))
# エンジン本体は IRODORI_BIN → bin/irodori-cpu の順で選ぶ。
BIN = os.environ.get("IRODORI_BIN") or str(DIST / "bin/irodori-cpu")


def find_model():
    # 置き場は models/ が正。speech.cpp のキャッシュに既にある場合はそちらも使う。
    local = DIST / "models/Irodori-TTS-1.3B-v5-Q8_0.gguf"
    if local.exists():
        return str(local)
    hits = glob.glob(str(pathlib.Path.home() /
        ".cache/speech.cpp/models/sakasegawa--Irodori-TTS-v5-Small-GGUF/*/Irodori-TTS-1.3B-v5-Q8_0.gguf"))
    if hits:
        return hits[0]
    raise SystemExit("モデルがありません。SETUP.md の手順で "
                     "models/Irodori-TTS-1.3B-v5-Q8_0.gguf へ置いてください。")


MODEL = find_model()
VOICES = {0: "sachiko_v5_20261215.voice.gguf", 10: "homupe_v5_20261215.voice.gguf"}
VOICE_DIR = DIST / "voices"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--text-file", type=pathlib.Path, required=True)
    ap.add_argument("--speaker", type=int, help="生成する話者（省略時は状態の選択）")
    args = ap.parse_args()
    text = args.text_file.read_text(encoding="utf-8").strip()
    chunks = split_speech_chunks(text)
    # 生成するのは選択中の話者だけ。全話者分は作らない。
    # 話者を変えたら、その時点で新しい話者分を生成する。
    selected = args.speaker if args.speaker is not None else load_state().get("speakerId")
    if selected not in VOICES:
        print(f"selected speaker {selected} is not irodori, skip")
        return
    order = [(i, selected) for i in range(len(chunks))]
    # 初回は cache/ が無い。無いと生成先を開けずに落ちる。
    (pathlib.Path(__file__).resolve().parent / "cache").mkdir(exist_ok=True)
    for idx, sp in order:
        path = cache_path(sp, 1.0, chunks[idx])
        if path.exists():
            print(f"cache hit chunk{idx} speaker{sp}")
            continue
        t0 = time.time()
        # 常駐エンジンへ依頼する。止まっている時だけ起こし、以後使い回す。
        # 14ステップ・seed 7・instructions・ステップキャッシュは係側の決まり。
        import engine_client
        engine_client.synthesize(sp, chunks[idx], path)
        print(f"generated chunk{idx} speaker{sp} {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
