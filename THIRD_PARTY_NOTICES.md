# 第三者部品とライセンス

このリポジトリのコード、カードの型、文書は MIT License です（LICENSE）。
声ファイルは VOICES.md の条件によります。
以下は、このソフトウェアが使う第三者の部品と、そのライセンスです。
モデルとエンジンの本体はこのリポジトリに含みません。利用者が別途取得します。

## 依存関係の一覧

| 部品 | 役割 | ライセンス | 同梱 |
|---|---|---|---|
| [irodori-cpu](https://github.com/nyosegawa/irodori-cpu)（nyosegawa） | サチコ／ホムペくんの生成エンジン | Apache License 2.0 | 本体は含まない。パッチのみ同梱 |
| [Irodori-TTS v5-Small](https://huggingface.co/Aratako/Irodori-TTS-v5-Small)（Aratako） | 音声モデル | MIT License＋モデルカードの倫理的制限 | 含まない |
| Semantic-DACVAE-Japanese-32dim（Aratako） | 音声コーデック。モデルファイルに含まれる | MIT License（基礎モデルは Apache License 2.0） | 含まない |
| [sakasegawa/Irodori-TTS-v5-Small-GGUF](https://huggingface.co/sakasegawa/Irodori-TTS-v5-Small-GGUF) | GGUF変換済みモデルファイルの配布元 | MIT License（コーデック基礎部は Apache License 2.0） | 含まない |
| [chibi-tts](https://github.com/simulacra-inc/chibi-tts)／[chibi-yomi](https://github.com/simulacra-inc/chibi-yomi)（simulacra-inc） | mio／yamato の生成と読み推定 | Apache License 2.0（重み・コードとも） | 含まない |
| ffmpeg | WAVからMP3への変換 | LGPL / GPL（ビルドによる） | 含まない。外部ツールとして呼ぶだけ |
| Python 3 | 生成スクリプトの実行 | PSF License | 含まない |
| [websockets](https://github.com/python-websockets/websockets) | 受け手のWebSocket接続 | BSD 3-Clause License | 含まない。requirements.txt で入れる |

## パッチについて（Apache License 2.0）

`patches/irodori-cpu-v0.2.0-custom.patch` は、irodori-cpu v0.2.0
（commit `76a4b65`、Apache License 2.0）への変更です。
このパッチは Apache License 2.0 の条件で配布されます。
ライセンス全文は `licenses/Apache-2.0.txt` にあります。

Apache License 2.0 の求めに従い、変更内容を明示します。

1. `src/synthesizer.cpp` — caption/styleキャッシュを常時有効化。
   公式では `--low-memory` のときだけ有効なキャッシュの条件を外しました。
2. `src/sampler.cpp` — ステップキャッシュを追加。
   環境変数 `IRODORI_STEP_CACHE` で指定したステップではDiTを回さず、
   前のステップの速度（velocity）を使い回します。

パッチを当ててビルドしたバイナリを配布する場合は、
Apache License 2.0 の条件（ライセンス文の同梱、変更の明示、
著作権表示の保持）に従ってください。

## モデルの利用制限

Irodori-TTS v5-Small は MIT License ですが、モデルカードに
倫理的制限があります。主なものは次のとおりです。

- 本人の明示の同意なしに、実在の人物（声優、著名人、公人など）の
  声を複製・模倣しないこと。
- 欺瞞的な音声（本人が言っていないことを言ったように見せる等）を
  作らないこと。

取得の際は、モデルカードの最新の記載を確認してください。

## 免責

第三者部品は、それぞれのライセンスの条件で「現状のまま」提供されます。
このソフトウェアの作者は、第三者部品の品質、正確さ、適合性について
保証しません。利用者は、各部品のライセンスと利用制限を
自分で確認し、従う責任を負います。
