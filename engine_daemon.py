#!/usr/bin/env python3
"""生成エンジンの常駐係。

毎文エンジンを起こさない。engine_client.ensure_engine() が
ping して、止まっている時だけこの係を起こす。係は
irodori-cpu worker（サチコ／ホムペくん、通常版14ステップ）と
chibi（mio／yamato）のモデルを読み込んだまま保ち、文ごとに
使い回す。worker が落ちていたら、次の依頼で起こし直す。

受け口は Unix socket data/engine.sock、1行JSON:
  {"type":"ping"} -> {"ok":true,"ready":true,"pid":...,...}
  {"type":"synth","speaker":0,"text":"...","out":"cache/xxx.wav"}
      -> {"ok":true,"seconds":...}
  {"type":"shutdown"} -> {"ok":true}（保守用。ローカルsocketのみ）
生成は直列化する。声・モデル・エンジンは参照のみで写さない。
chibi を読むため、起動Pythonは chibi の venv のものを使う
（engine_client が選ぶ）。venv が無い環境では mio／yamato だけ失敗する。
"""
import base64
import glob
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SOCK = DATA / "engine.sock"
DIST = Path(os.environ.get("SPEAKER_DIST",
    ROOT if (ROOT / "voices").exists() else ROOT.parent / "mini-player-dist"))
# エンジン本体は IRODORI_BIN → bin/irodori-cpu の順で選ぶ。
BIN = os.environ.get("IRODORI_BIN") or str(DIST / "bin/irodori-cpu")
IRODORI_VOICES = {0: ("sachiko", "sachiko_v5_20261215.voice.gguf"),
                  10: ("homupe", "homupe_v5_20261215.voice.gguf")}
CHIBI_VOICES = {350000: "mio", 350001: "yamato"}
INSTRUCTIONS = "自然で優しい丁寧な会話トーン。明瞭な発音で穏やかに話す。"


def find_model():
    local = DIST / "models/Irodori-TTS-1.3B-v5-Q8_0.gguf"
    if local.exists():
        return str(local)
    hits = glob.glob(str(Path.home() /
        ".cache/speech.cpp/models/sakasegawa--Irodori-TTS-v5-Small-GGUF/*/Irodori-TTS-1.3B-v5-Q8_0.gguf"))
    if hits:
        return hits[0]
    raise RuntimeError("モデルがありません（SETUP.md 参照）")


class Engine:
    def __init__(self):
        self.lock = threading.Lock()
        self.count = 0
        self.proc = None
        self.rate = None
        self.chibi = None  # (model, yomi, chibi_tts, numpy)

    def _start_irodori(self):
        cmd = [BIN, "worker", find_model(),
               "--threads", "2", "--precision", "int8", "--steps", "14"]
        for name, fname in IRODORI_VOICES.values():
            cmd += ["--add-voice", f"{name}={DIST / 'voices' / fname}"]
        env = {**os.environ, "IRODORI_STEP_CACHE": "more"}
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=sys.stderr, text=True, encoding="utf-8", bufsize=1,
            cwd=str(ROOT), env=env)
        ready = json.loads(self.proc.stdout.readline() or "{}")
        if ready.get("type") != "ready":
            raise RuntimeError(f"irodori worker did not start: {ready}")
        self.rate = ready["model"]["sample_rate"]
        print(f"irodori worker ready pid={self.proc.pid} rate={self.rate}",
              flush=True)

    def _synth_irodori(self, speaker, text, out):
        if self.proc is None or self.proc.poll() is not None:
            self._start_irodori()  # 止まっている時だけ起こす
        self.count += 1
        rid = str(self.count)
        req = {"type": "synthesize", "id": rid, "text": text,
               "voice": IRODORI_VOICES[speaker][0], "seed": 7,
               "instructions": INSTRUCTIONS}
        self.proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        pcm = bytearray()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                self.proc = None
                raise RuntimeError("irodori worker exited mid-sentence")
            ans = json.loads(line)
            if ans.get("id") != rid:
                continue
            if ans["type"] == "chunk":
                pcm += base64.b64decode(ans["pcm"])
            elif ans["type"] == "end":
                self._write_wav(out, bytes(pcm), self.rate)
                return
            elif ans["type"] == "error":
                raise RuntimeError(str(ans.get("error")))

    def _load_chibi(self):
        import numpy as np
        import chibi_tts
        from chibi_tts.text import reader as chibi_reader
        chibi_dir = DIST
        t0 = time.time()
        model = chibi_tts.load(str(chibi_dir / "models/chibi-tts"))
        yomi = chibi_reader(str(chibi_dir / "models/chibi-yomi"),
                            str(chibi_dir / "models/chibi-yomi/words.tsv"))
        self.chibi = (model, yomi, chibi_tts, np)
        print(f"chibi loaded {time.time() - t0:.1f}s", flush=True)

    def _synth_chibi(self, speaker, text, out):
        if self.chibi is None:
            self._load_chibi()  # 初回だけ読み込み、以後使い回す
        model, yomi, chibi_tts, np = self.chibi
        wav_tensor, _ = chibi_tts.speak(model, yomi, text, CHIBI_VOICES[speaker])
        arr = np.asarray(
            wav_tensor.numpy() if hasattr(wav_tensor, "numpy") else wav_tensor,
            dtype=np.float32).reshape(-1)
        pcm = (np.clip(arr, -1, 1) * 32767.0).astype("<i2").tobytes()
        self._write_wav(out, pcm, 24000)

    @staticmethod
    def _write_wav(out, pcm, rate):
        out_path = Path(out)
        if not out_path.is_absolute():
            out_path = ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_name(out_path.name + f".tmp{os.getpid()}")
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        tmp.replace(out_path)

    def synth(self, speaker, text, out):
        with self.lock:
            t0 = time.time()
            if speaker in IRODORI_VOICES:
                self._synth_irodori(speaker, text, out)
            elif speaker in CHIBI_VOICES:
                self._synth_chibi(speaker, text, out)
            else:
                raise ValueError(f"話者IDが不正: {speaker}")
            return {"ok": True, "seconds": round(time.time() - t0, 2),
                    "pid": os.getpid()}

    def status(self):
        return {"ok": True, "ready": True, "pid": os.getpid(),
                "irodoriPid": self.proc.pid if self.proc and
                self.proc.poll() is None else None,
                "chibiLoaded": self.chibi is not None,
                "count": self.count}


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    engine = Engine()
    try:
        SOCK.unlink()
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(SOCK))
    os.chmod(SOCK, 0o660)
    srv.listen(8)
    (DATA / "engine.pid").write_text(str(os.getpid()))
    print(f"engine daemon listening {SOCK} pid={os.getpid()}", flush=True)
    while True:
        conn, _ = srv.accept()
        with conn:
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            shutdown = False
            try:
                req = json.loads(data.decode("utf-8"))
                if req.get("type") == "ping":
                    resp = engine.status()
                elif req.get("type") == "shutdown":
                    resp = {"ok": True}
                    shutdown = True
                else:
                    resp = engine.synth(int(req["speaker"]), req["text"],
                                        req["out"])
            except Exception as e:  # noqa: BLE001 - 依頼ごとに返して常駐を保つ
                resp = {"ok": False, "error": str(e)}
            try:
                conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n")
                             .encode("utf-8"))
            except (BrokenPipeError, ConnectionResetError):
                pass
            if shutdown:
                if engine.proc and engine.proc.poll() is None:
                    engine.proc.terminate()
                return 0


if __name__ == "__main__":
    raise SystemExit(main())
