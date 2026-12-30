#!/usr/bin/env python3
"""Ultra mini Player（一番軽いプレイヤーの形）の軽い生成。

通常の生成プロセス（要約・他話者・大きな型の組み立て）を通らず、
指定した話者（省略時はサチコ）の文だけを生成し、圧縮して
assets/card-template-ultra.html へ埋め込む。添付なし。

使い方:
  python3 make_ultra.py --text-file <文> --out <カードHTML> --history-id <ID>
  python3 make_ultra.py --text-file <文> --speaker 10 --out <カードHTML> --history-id <ID>
話者ID: 0 サチコ（既定） / 10 ホムペくん / 350000 mio / 350001 yamato / 900001 Museの声
"""
import argparse, base64, json, os, subprocess, sys, wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from precache import cache_path, split_speech_chunks  # noqa: E402

# chibi用Pythonは CHIBI_PYTHON → 直下の .venv/bin/python → 起動時のPython の順で選ぶ。

def data_url(wav_path, fmt="mp3"):
    if fmt == "opus":
        cmd = ["ffmpeg", "-v", "error", "-i", str(wav_path),
               "-codec:a", "libopus", "-b:a", "24k", "-f", "ogg", "-"]
        mime = "audio/ogg;codecs=opus"
    else:
        cmd = ["ffmpeg", "-v", "error", "-i", str(wav_path),
               "-codec:a", "libmp3lame", "-b:a", "32k",
               "-write_id3v1", "0", "-id3v2_version", "0", "-f", "mp3", "-"]
        mime = "audio/mpeg"
    out = subprocess.run(cmd, check=True, capture_output=True).stdout
    return f"data:{mime};base64," + base64.b64encode(out).decode()

def peaks(wav_paths, n=136):
    # 全サンプルをリストに展開せず、塊ごとに読みながら136区間の最大値だけ残す（表示側で幅に合わせて束ねる）
    total = 0
    for p in wav_paths:
        with wave.open(str(p)) as w:
            if w.getsampwidth() == 2:
                total += w.getnframes() * w.getnchannels()
    if not total:
        return [0.3] * n
    bucket = max(1, -(-total // n))
    raw = [0] * n
    pos = 0
    for p in wav_paths:
        with wave.open(str(p)) as w:
            if w.getsampwidth() != 2:
                continue
            while True:
                frames = w.readframes(8192)
                if not frames:
                    break
                arr = array("h")
                arr.frombytes(frames[:len(frames) // 2 * 2])
                if sys.byteorder == "big":
                    arr.byteswap()
                off = 0
                while off < len(arr):
                    idx = min(n - 1, pos // bucket)
                    take = min(len(arr) - off, (idx + 1) * bucket - pos)
                    seg = arr[off:off + take]
                    peak = max(max(seg), -min(seg))
                    if peak > raw[idx]:
                        raw[idx] = peak
                    pos += take
                    off += take
    return [round(min(1.0, (v / 32768) * 1.4), 3) for v in raw]


MAX_CARD_BYTES = 1_000_000

def ensure_size(html):
    size = len(html.encode("utf-8"))
    if size > MAX_CARD_BYTES:
        raise SystemExit(
            f"カードが上限1MBを超えています（{size:,}バイト）。"
            "文を短くするか、--format opus を試してください。")
    return size

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text-file", type=Path, required=True)
    ap.add_argument("--speaker", type=int, default=0)  # 既定はサチコ
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--history-id", required=True)
    ap.add_argument("--format", default="mp3", choices=["mp3", "opus"])
    a = ap.parse_args()
    text = a.text_file.read_text(encoding="utf-8").strip()
    chunks = split_speech_chunks(text)
    if not chunks:
        raise SystemExit("テキストが空です。喋らせる文を書いてください。")
    # 指定話者だけを生成する。状態はウルトラ専用に分け、通常の状態に触らない。
    (ROOT / "state-ultra.json").write_text(json.dumps(
        {"auto": True, "mode": "full", "speakerId": a.speaker,
         "speed": 1, "gapMs": -1, "fixedSpeaker": a.speaker, "skin": "simple"}))
    env = dict(os.environ, MINI_PANEL_CHAT="ultra")
    # 話者IDの大小で振り分けず、既知の話者だけを明示する。
    if a.speaker in (0, 10):
        cmd = ["python3", "precache_irodori.py"]
    elif a.speaker in (350000, 350001):
        venv_py = ROOT / ".venv/bin/python"
        py = (os.environ.get("CHIBI_PYTHON")
              or (str(venv_py) if venv_py.exists() else sys.executable))
        cmd = [py, "precache_chibi.py"]
    elif a.speaker == 900001:
        cmd = ["python3", "precache_muse.py"]
    else:
        raise SystemExit(f"未対応の話者IDです: {a.speaker}")
    subprocess.run(cmd + ["--text-file", str(a.text_file.resolve())],
                   cwd=ROOT, env=env, check=True, capture_output=True)
    wavs = []
    for c in chunks:
        p = cache_path(a.speaker, 1.0, c, conversation="ultra")
        if not p.exists():
            raise SystemExit(f"キャッシュ不足: {c[:30]}")
        wavs.append(p)
    html = (ROOT / "assets/card-template-ultra.html").read_text(encoding="utf-8")
    html = (html.replace("__CHUNKS__", json.dumps([data_url(p, a.format) for p in wavs]))
                .replace("__PEAKS__", json.dumps(peaks(wavs)))
                .replace("__HID__", json.dumps(a.history_id)))
    ensure_size(html)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(html, encoding="utf-8")
    print(a.out, len(html), "chunks", len(chunks), "speaker", a.speaker)

if __name__ == "__main__":
    main()
