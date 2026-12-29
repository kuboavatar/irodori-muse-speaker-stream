#!/usr/bin/env python3
"""カードを組み立てる（常時埋め込み＋常時配置、表示判定はカード側）。

環境は返事のたびに不明が前提。生成側では判定しない。選択話者が
WebSpeechでない場合、全文と要約の両モード分を文ごとに並列生成し、
生成できた文からストリームへ置きつつ、文ごとのMP3（32kbps）を
カードへ埋め込んでからカードHTMLを書く。埋め込みチェックは無い。
選択話者一人は常に埋め込まれ、ストリーム配置も常に行う。
❌表示・再生可否・案内文は、カード自身が開かれた環境で外の音を
小さく試してその場で決める（結果はカード内だけに持ち、状態には
書かない。PCとiPhoneの両方で開いても表示が独立に決まる）。
話者を変えた場合は従来通りストリーム合図で生成する
（worker.js / receiver.py はそのまま）。
--stream-ok / --stream-ng は旧手順との互換のため受け付けるが無視する。

カードが1MB上限に近づく場合は、まず要約のみ埋め込みへ退避し、
それでも大きければ埋め込みなしにする。退避は標準出力に明示する。

manifest は合言葉を含むため history/ の外へ出さない。

使い方:
  MINI_PANEL_CHAT=<chat> python3 make_card.py \
      --text-file history/<chat>/<履歴ID>-reply.txt \
      --summary-file history/<chat>/<履歴ID>-summary.txt \
      --out history/<chat>/<履歴ID>-card.html --history-id <履歴ID> \
"""
import argparse
import base64
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import mouth_client
from precache import chat_slug, load_state, split_speech_chunks

TEMPLATE = ROOT / "assets/card-template.html"
TEMPLATE_SIMPLE = ROOT / "assets/card-template-simple.html"

# ウィジェットHTMLの上限（1,048,576バイト）に近づく前に退避する。
CARD_LIMIT_BYTES = 1_000_000
EMBED_BITRATE = 32


def selected(state):
    """初期選択の話者とモード。WebSpeech Lock のときは話者 None。"""
    fixed = state.get("fixedSpeaker")
    if isinstance(fixed, str):  # ws:名前
        speaker = None
    elif isinstance(fixed, int):
        speaker = fixed
    else:
        speaker = state.get("speakerId", 0)
        if isinstance(speaker, str):  # ws:名前（ロックなしで選択中）
            speaker = None
    mode = state.get("mode") if state.get("mode") in ("full", "summary") else "full"
    return speaker, mode


def generate_embed_and_place(speaker, chunks, text, card_id, write_token,
                             place_stream):
    """全文・要約を文ごとに並列生成し、埋め込み素材と配置結果を返す。

    同じ文は一度だけ生成する。place_stream のときは、生成できた文から
    ストリームへ置く。戻り値は (埋め込み {mode:[dataUrl...]},
    配置済み {mode:[文番号...]})。
    """
    from precache import muse_voice_file
    from publish_reply import generate_one, parallel_limit, to_mp3

    stream_bitrate = 64 if len(text or "") <= 140 else 32
    chat = chat_slug()

    limit = parallel_limit(speaker)
    unique = []
    for mode in mouth_client.MODES:
        for chunk in chunks[mode]:
            if chunk not in unique:
                unique.append(chunk)

    voice = None
    if speaker == 900001 and unique:
        # 最初の一文は控えを使わず生成し、今の声を確かめる。
        voice = generate_one(speaker, unique[0], chat, force=True)
        muse_voice_file(chat).parent.mkdir(parents=True, exist_ok=True)
        muse_voice_file(chat).write_text(voice, encoding="utf-8")

    def make_payloads(chunk):
        generate_one(speaker, chunk, chat, voice=voice)
        embedded = to_mp3(speaker, chunk, EMBED_BITRATE, chat, voice=voice)
        stream = (embedded if stream_bitrate == EMBED_BITRATE
                  else to_mp3(speaker, chunk, stream_bitrate, chat, voice=voice))
        return embedded, stream
    embedded = {mode: [None] * len(chunks[mode])
                for mode in mouth_client.MODES}
    placed = {mode: [] for mode in mouth_client.MODES}

    with ThreadPoolExecutor(max_workers=limit) as gen_pool, \
            ThreadPoolExecutor(max_workers=limit) as put_pool:
        payload_futures = {chunk: gen_pool.submit(make_payloads, chunk)
                           for chunk in unique}

        def place(mode, num, chunk):
            _embedded, stream = payload_futures[chunk].result()
            result = mouth_client.put_sentence_chunks(
                card_id, speaker, mode, num, write_token, stream)
            print(f"speaker{speaker} {mode} {num}/{len(chunks[mode])}文目を"
                  f"足した（{len(stream)} bytes, "
                  f"chunks={result.get('chunks')}, "
                  f"state={result.get('state')}）", flush=True)
            return mode, num

        put_futures = []
        if place_stream:
            for mode in mouth_client.MODES:
                for num, chunk in enumerate(chunks[mode], start=1):
                    put_futures.append(
                        put_pool.submit(place, mode, num, chunk))
        for mode in mouth_client.MODES:
            for i, chunk in enumerate(chunks[mode]):
                embedded_bytes, _stream = payload_futures[chunk].result()
                embedded[mode][i] = (
                    "data:audio/mpeg;base64,"
                    + base64.b64encode(embedded_bytes).decode())
        for fut in put_futures:
            mode, num = fut.result()  # 配置の失敗はここで表に出す
            placed[mode].append(num)
    for mode in placed:
        placed[mode].sort()
    return embedded, placed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--text-file", type=Path, required=True)
    ap.add_argument("--summary-file", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--history-id", default="")
    ap.add_argument("--ttl", type=int, default=mouth_client.DEFAULT_TTL)
    stream_group = ap.add_mutually_exclusive_group()
    stream_group.add_argument("--stream-ok", dest="stream_ok",
                              action="store_true", default=None,
                              help="互換のため受け付けるが無視する（表示判定はカード側）")
    stream_group.add_argument("--stream-ng", dest="stream_ok",
                              action="store_false",
                              help="互換のため受け付けるが無視する（表示判定はカード側）")
    args = ap.parse_args()

    text = args.text_file.read_text(encoding="utf-8").strip()
    summary = (args.summary_file.read_text(encoding="utf-8").strip()
               if args.summary_file else text)
    chunks = {"full": split_speech_chunks(text),
              "summary": split_speech_chunks(summary)}
    if not chunks["full"]:
        print("返事文が空")
        return 2
    state = dict(load_state())
    state.pop("embedded", None)  # 埋め込みチェックは廃止。常時埋め込み。
    state.pop("streamOk", None)  # 表示判定はカード側。その場で試す。
    ttl = int(state.get("ttlSeconds") or args.ttl)
    speaker, mode = selected(state)

    card_id = mouth_client.new_card_id()
    token, write_token, exp = mouth_client.issue(card_id, ttl)
    counts = {mode: len(chunks[mode]) for mode in mouth_client.MODES}
    mouth_client.register_index(card_id, write_token, counts, exp)
    index = mouth_client.audio_index(card_id, token, counts)

    # 選択話者は常に埋め込み、ストリーム配置も常に行う。
    # 表示判定はカードが開かれた環境でその場で行うため、ここでは分岐しない。
    embedded = None
    embedded_mode = "webspeech" if speaker is None else "none"
    placed = {mode: [] for mode in mouth_client.MODES}
    if speaker is not None:
        place_stream = True
        embedded_chunks, placed = generate_embed_and_place(
            speaker, chunks, text, card_id, write_token, place_stream)
        embedded = {"speakerId": speaker,
                    "full": embedded_chunks["full"],
                    "summary": embedded_chunks["summary"]}
        embedded_mode = "both"

    # 見た目は通常版とシンプル版の2つ。状態の ui で選ぶ。
    template = TEMPLATE_SIMPLE if state.get("ui") == "simple" else TEMPLATE
    template_text = template.read_text(encoding="utf-8")

    def render(embedded_value):
        html = (template_text
                .replace("__AUDIO_INDEX__", json.dumps(index))
                .replace("__EXP__", str(exp))
                .replace("__PREPARED__", json.dumps(
                    {"speakerId": speaker if speaker is not None else 0,
                     "mode": mode}))
                .replace("__DATA__", json.dumps(
                    {"full": {"text": text, "chunks": chunks["full"]},
                     "summary": {"text": summary,
                                 "chunks": chunks["summary"]}},
                    ensure_ascii=False))
                .replace("__STATE__", json.dumps(state, ensure_ascii=False))
                .replace("__CREATED__", str(int(time.time() * 1000)))
                .replace("__HISTORY_ID__", json.dumps(args.history_id))
                .replace("__EMBEDDED__", json.dumps(embedded_value)))
        # Museの声の表示名。状態に自分の名前があればそれを出す。
        # 無ければ「Museの声」のまま（配布先で名前が合わないため）。
        voice_name = str(state.get("museVoiceName") or "").strip()
        if voice_name:
            html = html.replace(
                '"speaker_name": "Museの声", "style_name": "自分の声"',
                '"speaker_name": ' + json.dumps(voice_name,
                                                ensure_ascii=False)
                + ', "style_name": "Museの声"')
            html = html.replace("900001:'Museの声'",
                                "900001:" + json.dumps(
                                    voice_name + "・Museの声",
                                    ensure_ascii=False))
        return html

    html = render(embedded)
    if embedded is not None and len(html.encode("utf-8")) > CARD_LIMIT_BYTES:
        # 1MB上限への退避: まず要約のみ埋め込み、それでも大きければ無し。
        summary_only = {"speakerId": speaker, "full": [],
                        "summary": embedded["summary"]}
        html = render(summary_only)
        embedded_mode = "summary"
        print(f"警告: カードが上限に近づくため要約のみ埋め込みへ退避した"
              f"（{len(html.encode('utf-8'))} bytes）", flush=True)
        if len(html.encode("utf-8")) > CARD_LIMIT_BYTES:
            html = render(None)
            embedded_mode = "none"
            print(f"警告: 要約のみでも上限を超えるため埋め込みなしへ"
                  f"退避した（{len(html.encode('utf-8'))} bytes）。"
                  f"ストリーム不可環境では選択話者は鳴らない",
                  flush=True)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = args.out.with_name(args.out.name + f".tmp{os.getpid()}")
    tmp_out.write_text(html, encoding="utf-8")
    tmp_out.replace(args.out)

    generated = {}
    if speaker is not None:
        for m in mouth_client.MODES:
            if placed[m]:
                generated[f"{speaker}|{m}"] = placed[m]
    manifest = {
        "version": 4,
        "historyId": args.history_id,
        "chat": chat_slug(),
        "cardId": card_id,
        "token": token,
        "writeToken": write_token,
        "exp": exp,
        "ttl": ttl,
        "text": text,
        "summary": summary,
        "chunks": chunks,
        "state": state,
        "index": index,
        "counts": counts,
        "generated": generated,
        "prepared": ({"speakerId": speaker, "mode": mode}
                     if speaker is not None and placed[mode] else None),
        "streamOk": "browser",  # 表示判定はカード側（ブラウザ側）
        "embeddedMode": embedded_mode,
    }
    manifest_path = args.out.with_name(args.out.name + ".manifest.json")
    tmp_manifest = manifest_path.with_name(
        manifest_path.name + f".tmp{os.getpid()}")
    tmp_manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp_manifest.replace(manifest_path)

    print(args.out, len(html.encode("utf-8")), "bytes",
          "chunks", len(chunks["full"]),
          "summaryChunks", len(chunks["summary"]),
          "embedded", embedded_mode,
          "placed", {m: len(placed[m]) for m in placed})
    print("manifest:", manifest_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
