#!/usr/bin/env python3
"""返事の入口。埋め込み済みカードを作る。

make_card.py が選択話者の全文・要約を文ごとに並列生成し、
ストリームへ置きつつ、文ごとのMP3を埋め込んでカードHTMLを書く。
表示判定（❌・再生可否・案内文）はカード自身が開かれた環境で
その場で行うため、生成側で環境判定はしない。できたカードを貼る。
配置が済んでいれば publish_reply.py は不要で、不足の補完にだけ使う。
--publish を付けると続けて publish_reply.py で配置の完了を確認する。
--stream-ok / --stream-ng は旧手順との互換のため受け付けるが無視する。

使い方:
  MINI_PANEL_CHAT=<chat> python3 make_reply.py \
      history/<chat>/<履歴ID>-reply.txt \
      history/<chat>/<履歴ID>-summary.txt \
      history/<chat>/<履歴ID>-card.html <履歴ID>
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--publish"]
    publish = "--publish" in sys.argv[1:]
    stream_flags = [a for a in args if a in ("--stream-ok", "--stream-ng")]
    args = [a for a in args if a not in ("--stream-ok", "--stream-ng")]
    reply, summary, out, hid = args[:4]
    subprocess.run([sys.executable, "make_card.py", "--text-file", reply,
                    "--summary-file", summary, "--out", out,
                    "--history-id", hid, *stream_flags],
                   cwd=ROOT, check=True)
    manifest = str(Path(out).with_name(Path(out).name + ".manifest.json"))
    if publish:
        subprocess.run([sys.executable, "publish_reply.py",
                        "--manifest", manifest], cwd=ROOT, check=True)
    else:
        # 出力に手順の命令文を書かない（道具の結果の安全チェックに
        # 引っかかることがある）。状態だけを出す。
        print("card ready:", manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
