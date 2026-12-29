#!/usr/bin/env python3
"""環境判定の裏カードを作る（使い捨て）。

短い期限の合言葉を発行し、空インデックス登録＋小さな無音MP3を
1文置いて、その .status.cache 住所を読む探査HTMLを書く。
カード枠から外の音が読める環境かどうかを、実際に読んで判定する。
結果はカードの状態に {probeStarted, probeOk, ua, screen, touch, at}
として書かれるので、エージェントが状態を読んで知る。

診断用。毎返事の手順の必須ステップではない（表示判定は
カード自身が開かれた環境でその場で行う）。環境を確かめたいときに
present_now で出し、状態を読んで結果を知る。manifest は合言葉を含むため
history/ の外へ出さない（--out は history/<chat>/ の中へ）。

使い方:
  MINI_PANEL_CHAT=<chat> python3 make_probe.py \
      --out history/<chat>/<履歴ID>-probe.html
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import mouth_client
from precache import chat_slug

# 判定用の合言葉は短い期限でよい（使い捨て）。
PROBE_TTL = 10 * 60
PROBE_SPEAKER = 0


def silent_mp3() -> bytes:
    """小さな無音MP3（約0.1秒）。外部ダウンロードはしない。"""
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi",
         "-i", "anullsrc=r=24000:cl=mono", "-t", "0.1",
         "-codec:a", "libmp3lame", "-b:a", "32k", "-f", "mp3", "pipe:1"],
        check=True, capture_output=True)
    return proc.stdout


def probe_html(status_url: str) -> str:
    return """<div style="box-sizing:border-box;padding:2px 8px;font-size:11px;line-height:1.4;color:var(--hatch-widget-muted)">判定中…</div>
<script>
(function(){
  function write(ok){
    try{window.hatchWidget.setState({probeStarted:true,probeOk:ok,ua:navigator.userAgent,screen:screen.width+'x'+screen.height,touch:navigator.maxTouchPoints,at:Date.now()});}catch(e){}
  }
  try{window.hatchWidget.setState({probeStarted:true,probeOk:null,ua:navigator.userAgent,screen:screen.width+'x'+screen.height,touch:navigator.maxTouchPoints,at:Date.now()});}catch(e){}
  var a=new Audio();var done=false;
  function finish(ok){if(done)return;done=true;write(ok);
    document.querySelector('div').textContent=ok?'判定：ストリーム可':'判定：ストリーム不可';}
  a.preload='metadata';
  a.onloadedmetadata=function(){finish(true);};
  a.onerror=function(){finish(false);};
  setTimeout(function(){finish(false);},3000);
  a.src=__STATUS_URL__+'&probe='+Date.now();
})();
</script>
""".replace("__STATUS_URL__", json.dumps(status_url))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--ttl", type=int, default=PROBE_TTL)
    args = ap.parse_args()

    card_id = mouth_client.new_card_id()
    token, write_token, exp = mouth_client.issue(card_id, args.ttl)
    counts = {"full": 1, "summary": 1}
    mouth_client.register_index(card_id, write_token, counts, exp)
    mouth_client.put_sentence_chunks(
        card_id, PROBE_SPEAKER, "full", 1, write_token, silent_mp3())
    status_url = mouth_client.status_url(
        card_id, PROBE_SPEAKER, "full", 1, token)

    html = probe_html(status_url)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = args.out.with_name(args.out.name + f".tmp{os.getpid()}")
    tmp_out.write_text(html, encoding="utf-8")
    tmp_out.replace(args.out)

    manifest = {
        "kind": "probe",
        "chat": chat_slug(),
        "cardId": card_id,
        "token": token,
        "writeToken": write_token,
        "exp": exp,
        "ttl": args.ttl,
    }
    manifest_path = args.out.with_name(args.out.name + ".manifest.json")
    tmp_manifest = manifest_path.with_name(
        manifest_path.name + f".tmp{os.getpid()}")
    tmp_manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp_manifest.replace(manifest_path)

    print(args.out, len(html.encode("utf-8")), "bytes")
    print("manifest:", manifest_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
