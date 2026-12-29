#!/usr/bin/env python3
"""3層からストリーミング版カードの型を組み立てる。

- 見た目層 card-src/view.html
  レイアウト・CSS・スキン・シンプルUI・波形・選択表示・操作の骨格。
  状態・話者・埋め込みの処理も操作と密着しているためこちらに置く。
- 中間層 card-src/middle.js
  通信（恒久アドレス・合図・完了待ち・再試行・期限）＝音の口。
  部品は区切り行 // === MIDDLE: 名前 === で分ける。
- ビルド（このファイル）
  見た目層の差し込み口 /*__MIDDLE:名前__*/ へ中間層の部品を入れて
  assets/card-template.html を生成する。土台への置換はしない。

差分の洗い出しと分類は card-src/INVENTORY.md。
旧方式（土台 mini-player-dist への置換）は build_template_legacy.py に
履歴・参照用として残してある。今の直しは入っていないので回さないこと。

使い方: python3 build_template.py
出力: assets/card-template.html（生成物。直接編集しない）
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VIEW = ROOT / "card-src" / "view.html"
MIDDLE = ROOT / "card-src" / "middle.js"
OUT = ROOT / "assets" / "card-template.html"

SECTION_RE = re.compile(r"^// === MIDDLE: ([a-z0-9-]+) ===\n", re.M)
SLOT_RE = re.compile(r"^/\*__MIDDLE:([a-z0-9-]+)__\*/\n", re.M)


def load_sections(text: str) -> dict:
    parts = SECTION_RE.split(text)
    # parts[0] は冒頭コメント、以降は名前・本文の繰り返し
    sections = {}
    for name, body in zip(parts[1::2], parts[2::2]):
        if name in sections:
            raise SystemExit(f"中間層の部品名が重複: {name}")
        sections[name] = body
    if not sections:
        raise SystemExit("中間層の部品が見つからない")
    return sections


def main() -> int:
    view = VIEW.read_text(encoding="utf-8")
    sections = load_sections(MIDDLE.read_text(encoding="utf-8"))
    slots = SLOT_RE.findall(view)
    if sorted(slots) != sorted(sections):
        raise SystemExit(
            f"差し込み口と部品が合わない: 口={sorted(slots)} 部品={sorted(sections)}")
    html = SLOT_RE.sub(lambda m: sections[m.group(1)], view)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(OUT, len(html.encode("utf-8")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
