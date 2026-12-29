#!/usr/bin/env python3
"""共通部品：文の分割、音声キャッシュの置き場、チャットごとの状態読み込み。

生成そのものは precache_irodori.py（サチコ／ホムペくん）と
precache_chibi.py（mio／yamato）が行う。
"""
import hashlib
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "cache"


def chat_slug() -> str:
    # 状態はサイドチャットごとに分ける。
    # MINI_PANEL_CHAT=aisatsu のように指定し、state-aisatsu.json を使う。
    # 未指定の場合は state-default.json を使う。
    return os.environ.get("MINI_PANEL_CHAT", "").strip() or "default"


def state_path() -> Path:
    return ROOT / f"state-{chat_slug()}.json"


def load_state() -> dict:
    p = state_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def split_speech_chunks(text: str, max_chars: int = 40):
    # 生成の単位は文の句切れ（。！？）で、文同士はつながない。
    # 複数文を1チャンクにまとめると生成音声が途中で切れることがある。
    # 1文が長いときだけ読点（、）で分ける。カード側でつないで再生する。
    s = (text or "").strip()
    if not s:
        return []
    raw_sents = [x.strip() for x in re.split(r"(?<=[。！？!?\n])\s*", s) if x.strip()]
    chunks = []
    for sent in raw_sents:
        if len(sent) <= max_chars:
            chunks.append(sent)
            continue
        buf = ""
        for part in re.split(r"(?<=、)", sent):
            if buf and len(buf) + len(part) > max_chars:
                chunks.append(buf)
                buf = part
            else:
                buf += part
        if buf:
            chunks.append(buf)
    return chunks


def muse_voice_file(conversation: str) -> Path:
    # Museの声は変えられるため、今の声の識別子を会話ごとに残す。
    # 最初の一文を生成したときに precache_muse が書き、読み手はここを見る。
    return CACHE / f".muse-voice-{conversation}.txt"


def cache_path(speaker_id: int, speed: float, text: str,
               voice: str = None, conversation: str = None) -> Path:
    # 控えは同じ会話・同じ話者・同じ文のときだけ使う。
    # 別の会話や別の話者（Museの声を変えた場合を含む）の控えは使わない。
    conv = conversation or chat_slug()
    if speaker_id == 900001 and voice is None:
        vf = muse_voice_file(conv)
        voice = vf.read_text(encoding="utf-8").strip() if vf.exists() else "unknown"
    key = hashlib.sha1(
        f"{conv}|{speaker_id}|{voice or ''}|{speed}|{text}".encode("utf-8")).hexdigest()
    return CACHE / f"{key}.wav"
