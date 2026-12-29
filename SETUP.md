# セットアップ手順

ストリーミング版は単体で動きます。声ファイルとカスタム版パッチは同梱し、モデルとエンジンは下の手順で揃えます。  
外部ダウンロードは、何をどこから落とすか宣言して、許可を得てから行います。

全体の流れは次のとおりです。

1. `ffmpeg` と Python 3（＋受け手用パッケージ）を用意する
2. `irodori-cpu` 本体を `bin/` に置く（サチコ／ホムペくんを使う場合）
3. Irodori-TTS v5 モデル（約 1.6GB）を `models/` に置く（サチコ／ホムペくんを使う場合）
4. `chibi-tts` を入れる（mio／yamato を使う場合）
5. 音の置き場と読み口を用意する（Cloudflare KV ＋ Durable Object ＋ Worker）
6. 受け手（`receiver.py`）を起こす
7. コンフィグ（`state-<chat>.json`）を用意する
8. コピー先で動作確認する

※ Museの声（`900001`）や端末の声（WebSpeech）だけを使う場合は、手順 2〜4 を飛ばして構いません。

## 1. ffmpeg と Python 3

- `ffmpeg` は生成した WAV を MP3 へ変換するのに使います。`ffmpeg -version` が通ることを確かめてください。
- Python 3 で生成スクリプトを動かします。受け手（`receiver.py`）が使う WebSocket パッケージは、宣言して許可を得てから入れます。

  ```sh
  pip install -r requirements.txt
  ```

  `chibi-tts` を使う場合は手順 4 の導入も行います。

## 2. irodori-cpu 本体（サチコ／ホムペくんを使う場合）

サチコ／ホムペくんの声を作るエンジンです。本体を `bin/irodori-cpu` に置きます。

### 公式版を使う場合

[nyosegawa/irodori-cpu](https://github.com/nyosegawa/irodori-cpu) の v0.2.0 リリースから環境に合うバイナリを取得して `bin/irodori-cpu` に置きます。  
公式版でもこの一式は動きます。生成側が付ける環境変数 `IRODORI_STEP_CACHE` は公式版では無視されるだけです。

### カスタム版を使う場合（作者の環境）

作者が使っているのは、公式 v0.2.0（commit `76a4b65`）に [`patches/irodori-cpu-v0.2.0-custom.patch`](patches/irodori-cpu-v0.2.0-custom.patch) を当ててビルドした版です。改変は 2 件です。

1. **caption/style キャッシュの常時有効化**（`src/synthesizer.cpp`）  
   公式 v0.2.0 では `--low-memory` のときだけ効くキャッシュを通常時も有効にします。worker 常駐で同じ instructions を繰り返すときにトークン化と符号化を省け、音は変わりません。
2. **ステップキャッシュ**（`src/sampler.cpp`）  
   環境変数 `IRODORI_STEP_CACHE` で指定したステップでは DiT を回さず前のステップの速度（velocity）を使い回します。モードは `half`（8ステップ目から偶数ステップを飛ばす）／`more`（6から）／`all`（2から）と外挿版の `halfx`／`morex` です。速くなる代わりに音は別テイクになります。環境変数を付けなければ公式と同じ動きです。

この一式では生成時に `IRODORI_STEP_CACHE=more`（14ステップ中 6・8・10・12 を飛ばす形）を付けています。  
実測（2026-12-18、threads 2・int8、通常版14ステップ＋alternating＋`more`、同じ文・seed の中央値）では、サチコ 3.893秒 → 3.144秒、ホムペくん 4.541秒 → 3.528秒でした。

ビルドには `git`、`cmake`、C++ コンパイラが必要です。

```sh
git clone https://github.com/nyosegawa/irodori-cpu.git
cd irodori-cpu
git checkout 76a4b65
git apply /path/to/irodori-muse-speaker-stream/patches/irodori-cpu-v0.2.0-custom.patch
cmake -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
mkdir -p /path/to/irodori-muse-speaker-stream/bin
cp build/irodori-cpu /path/to/irodori-muse-speaker-stream/bin/
```

置けたら確認します（カスタム版でもバージョン表示は公式と同じです）。

```sh
bin/irodori-cpu --version
# irodori-cpu 0.2.0
```

## 3. Irodori-TTS v5 モデル（サチコ／ホムペくんを使う場合）

モデル本体（約 1.6GB）は配布物に含みません。取得許可を得てから、`models/Irodori-TTS-1.3B-v5-Q8_0.gguf` へ置きます。

`irodori-cpu` の `pull` で取得できます。

```sh
bin/irodori-cpu pull irodori-tts-v5
```

表示されたファイルを `models/Irodori-TTS-1.3B-v5-Q8_0.gguf` へコピーしてください。`speech.cpp` のキャッシュ（`~/.cache/speech.cpp/models/` 以下）に既に同じファイルがある場合は、コピーしなくてもそちらを読みます。

声ファイル（サチコ／ホムペくん）は `voices/` に同梱しているため、追加取得は不要です。

## 4. chibi（mio／yamato を使う場合）

生成するのは選択中の話者だけです。mio／yamato を使う場合だけ `chibi-tts` が要ります。  
Museの声（`900001`）は Muse 標準の声生成を使うため、追加の用意は不要です。

1. Python 環境に `chibi-tts` を入れます。生成スクリプトは `python3` で実行されるため、`python3 -c "import chibi_tts"` が通る環境にしてください。venv を使う場合は、その venv の Python で実行します（`make_ultra.py` では環境変数 `CHIBI_PYTHON` → フォルダ直下の `.venv/bin/python` → 起動時 Python の順で自動選択されます）。
2. chibi モデルを公式の取得元からダウンロードして、次の構成で置きます。
   - 音声モデル: Hugging Face `simulacra-inc/chibi-tts` の `model.safetensors` と `config.json`（約 18MB）
   - 読み推定: Hugging Face `simulacra-inc/chibi-yomi` の `model.safetensors`、`config.json`、`words.tsv`（約 40MB）
   - 公式リポジトリ: https://github.com/simulacra-inc/chibi-tts

```text
models/chibi-tts/    （音声モデル）
models/chibi-yomi/   （読み推定。words.tsv を含む）
```

モデルは配布物に含みません。取得元とサイズを宣言して、許可を得てから落としてください。

## 5. 音の置き場と読み口

選択話者の音はカードへ埋め込み、外の置き場へも常に置きます。表示判定（❌・再生可否・案内文）はカード自身が開かれた環境でその場で行います。  
置き場は Cloudflare Workers KV と Durable Object、読み口は Worker で、住所は次の形です。

```text
https://<自分のドメイン>/voice/<カードID>/<話者ID>/<モード>/<文番号>.cache?t=<合言葉>
```

- 合言葉はカードごとに裏側だけがランダム発行し、期限つきです。KV には合言葉の SHA-256 ハッシュと期限だけを置きます。合言葉なし・違い・期限切れは `403`、合えば `200` で `audio/mpeg` を返します。
- 音声・合図・状態は Durable Object へ置きます。KV `list` 操作は使いません。
- 書き込みは `mouth_client.py` から Cloudflare API で行います。認証は環境変数 `CF_API_TOKEN`（「Edit Cloudflare Workers」テンプレートで自分のゾーン・アカウントに絞ったトークン）を使います。Muse のコネクタ `custom.cf-deploy` がある環境ではそちらでも通ります。

詳しい手順は [CLOUDFLARE.md](CLOUDFLARE.md) を参照してください。要点は次の 4 ステップです。

1. KV 名前空間を作り、アカウント ID・ゾーン ID・KV 名前空間 ID・住所の土台を環境変数で設定します。

   ```sh
   export MOUTH_BASE_URL=https://<自分のドメイン>/voice
   export CF_ACCOUNT_ID=<アカウントID>
   export CF_ZONE_ID=<ゾーンID>
   export CF_KV_NAMESPACE_ID=<KV名前空間ID>
   export MOUTH_ROUTE_PATTERN='<自分のドメイン>/voice/*'
   export CF_API_TOKEN=<APIトークン>
   ```

2. 受け手の合言葉を作ります（手元の `data/` にだけ置き、配布物へ入れません）。

   ```sh
   mkdir -p data
   python3 -c "import secrets; open('data/receiver-secret.txt','w').write(secrets.token_urlsafe(32))"
   chmod 600 data/receiver-secret.txt
   ```

3. Worker を登録します（受け手の合言葉は Worker の設定値として渡ります）。

   ```sh
   python3 deploy_worker.py
   ```

4. ルート `<自分のドメイン>/voice/*` を Worker へ向けてください。

## 6. 受け手を起こす

話者を変えて再生を押した合図は、Worker から受け手へ WebSocket で押し返されます。受け手はカードを出す前に、止まっていたら起こしておきます（自動復旧する watchdog は末尾の節を参照）。

```sh
setsid nohup python3 receiver.py >> data/receiver.log 2>&1 < /dev/null &
```

受け手が繋がっていない間の合図は Worker 側に残り、繋ぎ直したときに押し返されます。合図を受けると、エンジンが止まっていれば自動で起こして生成と配置を始めます。

## 7. コンフィグ

状態はサイドチャットごとに分けます。チャットごとに雛形をコピーします。

```sh
cp state.example.json state-<chat>.json
```

生成のときは、どのチャットの状態かを環境変数で示します。

```sh
MINI_PANEL_CHAT=<chat> python3 make_reply.py \
  history/<chat>/<履歴ID>-reply.txt \
  history/<chat>/<履歴ID>-summary.txt \
  history/<chat>/<履歴ID>-card.html <履歴ID>
```

各設定項目の意味は [README.md](README.md) の「設定（コンフィグ）」を参照してください。最初は雛形のまま（自動再生オン・全文・サチコ）で構いません。話者や Lock はカード側で変えられ、その変更が次のカードへ持ち越されます。合言葉と音声の期限を変えたい場合は `ttlSeconds` を指定します（既定 12 時間）。

## 8. 動作確認

配布用そのものは触らず、コピー先で確かめます。

1. このフォルダを別の場所へコピーします。
2. コピー先の中で `state.example.json` を `state-<chat>.json` にコピーします。
3. 短い返事文と要約文のファイルを用意し、`make_reply.py` で埋め込み済みカードを作り、チャットに貼って喋れば成功です（環境判定はカード側が自動で行います。配置が不足している場合だけ `publish_reply.py` で補完します）。
4. もう 1 枚作って、自動で喋るのは最新だけか、前のカードは再生ボタンで聞けるか、ストリームが通る環境で話者を切り替えて再生を押すとその話者分だけ生成されて鳴るかも確かめてください。

## うまくいかないとき

- **話者を変えても喋らない** — 受け手（`receiver.py`）が動いているか、`data/receiver.log` に「Workerへ繋がった」と出ているか確認してください。止まっていれば起こし直してください（合図は Worker 側に残るため再接続時に押し返されます）。
- **カードが生成待ちのまま鳴らない** — `make_reply.py` の出力で配置が足りているか、不足なら `publish_reply.py` を回したか、manifest の場所が合っているか確認してください。選択話者は埋め込みで鳴るため、鳴らない場合は 1MB 退避の警告が出ていないかも確認してください。合言葉の期限切れは `403` になるため、新しいカードを作り直してください。
- **「モデルがありません」と出る** — `models/Irodori-TTS-1.3B-v5-Q8_0.gguf` の場所を確認してください。声ファイルは同梱の `voices/` にあります。
- **生成が遅い** — 生成は選択話者だけを文ごとに並列で行います。UI は全部そろってから出るため、長文ではその分待ちます。
- **前のカードも自動で喋る** — 自動再生は「まだ一度も再生されていない最新のカード」だけの仕様です。
- **話者が勝手に変わる** — `state-<chat>.json` の `speakerId` と `fixedSpeaker` を確認し、状態ファイルをチャット間で共有していないか確かめてください。
- **chibi で落ちる** — `python3 -c "import chibi_tts"` と `models/chibi-tts/`、`models/chibi-yomi/words.tsv` を確認してください。mio／yamato を使わない場合は別の話者（サチコ・ホムペくん・Museの声など）を選んでください。

## 受け手の watchdog（任意）

受け手は環境切替などで静かに止まることがあります。自動で立て直す仕組みを 2 種類用意しています（どちらか一方で十分です）。

1. **systemd（ユーザー起動係）**: `systemd/speaker-mouth-receiver.service` を `~/.config/systemd/user/` へ置き、`WorkingDirectory` を自分のパスへ直してから有効化します。`Restart=always` で落ちたら 3 秒後に再起動し、`WatchdogSec=30` と `systemd/heartbeat.py` で固まった場合も立て直します。
2. **Muse の watchdog**: `systemd/receiver-watch.sh` を 1 分ごとの watchdog script として登録すると、受け手が止まっていたときにスクリプトが直接起こします（エージェントやトークンは消費しません）。
