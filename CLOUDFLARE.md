# Cloudflare の用意と設定

ストリーミング版は、音の置き場と読み口に Cloudflare を使います。
声は手元のマシンで作ります。Cloudflare にあるのは、音と合図の
置き場と、カードが取りに行く読み口だけです。

## 何をどこに置くか

| 置き場 | 置くもの |
|---|---|
| Worker `speaker-mouth` | 読み口。認証、音の返却、合図の受け取りと受け手への押し返し |
| Durable Object `MouthDO` | 音声、合図、文の状態。カードごとに1つ |
| KV 名前空間 | 認証記録だけ。カードごとに1件、合言葉のハッシュと期限 |
| ルート `<自分のドメイン>/voice/*` | 上の住所を Worker へ向ける |

KV の list 操作（一覧取得）は使いません。名前空間IDは設定として
持ち、一覧取得で探しません。

## 前提

- Cloudflare アカウントがあること。
- 自分のドメインが Cloudflare のゾーンとして有効になっていること。
  ルートはそのドメインの下に作ります。
- Workers 無料プランで動きます。有料プランは要りません。

## 1. APIトークンを作る

Cloudflare の画面で、APIトークンを「Edit Cloudflare Workers」
テンプレートから作ります。対象は自分のアカウントと自分のゾーンに
絞ってください。トークンは金庫側か環境変数で渡し、ファイルや
チャットへ書かないでください。

```sh
export CF_API_TOKEN=<APIトークン>
```

Muse のコネクタで Cloudflare 書き込み用が用意されている環境では、
そちらでも通ります。その場合はトークンを手元へ置きません。

## 2. IDを集める

次の3つを Cloudflare の画面で確認します。

- アカウントID — アカウントの概要ページ
- ゾーンID — ドメイン（ゾーン）の概要ページ
- KV名前空間ID — 次の手順で作った名前空間の詳細

## 3. KV名前空間を作る

Cloudflare の画面で Workers & Pages → KV から、名前空間を1つ
作ります。名前は任意です。作ったら名前空間IDを控えます。

APIで作る場合はこうです。

```sh
curl -X POST "https://api.cloudflare.com/client/v4/accounts/<アカウントID>/storage/kv/namespaces" \
  -H "Authorization: Bearer $CF_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"title":"speaker-mouth"}'
```

返ってきた `id` が名前空間IDです。

## 4. 設定を環境変数で示す

```sh
export MOUTH_BASE_URL=https://<自分のドメイン>/voice
export CF_ACCOUNT_ID=<アカウントID>
export CF_ZONE_ID=<ゾーンID>
export CF_KV_NAMESPACE_ID=<KV名前空間ID>
export MOUTH_ROUTE_PATTERN='<自分のドメイン>/voice/*'
export CF_API_TOKEN=<APIトークン>
```

セッションが替わると消えるので、残す場合は `data/env.sh` に
書いて権限を絞り、使う前に読み込みます。配布物へは入れません。

```sh
mkdir -p data
chmod 600 data/env.sh
source data/env.sh
```

## 5. 受け手の合言葉を作る

合図を受け取る受け手と Worker の間で使う合言葉です。
手元の `data/` にだけ置き、配布物へ入れません。

```sh
mkdir -p data
python3 -c "import secrets; open('data/receiver-secret.txt','w').write(secrets.token_urlsafe(32))"
chmod 600 data/receiver-secret.txt
```

## 6. Workerを登録する

```sh
python3 deploy_worker.py
```

これで Worker `speaker-mouth` が登録され、KV・Durable Object・
受け手の合言葉が結び付きます。Durable Object は初回だけ
SQLite 方式で作られます。再実行しても作り直しません。

## 7. ルートを向ける

`<自分のドメイン>/voice/*` を Worker `speaker-mouth` へ向けます。
Cloudflare の画面では、ドメイン → Workers Routes から追加します。
登録コードはルートを作らないので、この手順は省けません。

APIで作る場合はこうです。

```sh
curl -X POST "https://api.cloudflare.com/client/v4/zones/<ゾーンID>/workers/routes" \
  -H "Authorization: Bearer $CF_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"pattern":"<自分のドメイン>/voice/*","script":"speaker-mouth"}'
```

## 8. 確かめる

合言葉なしで叩くと 403 が返れば、読み口まで届いています。

```sh
curl -o /dev/null -w '%{http_code}\n' https://<自分のドメイン>/voice/test/0/full/0.cache
```

404 や接続エラーなら、ルートが向いていないか、ドメインの
ゾーンが有効になっていません。

## 無料枠と止まり方

Workers 無料プランの上限の目安です。超えたら課金ではなく、
その日の分が止まります（UTC 0時に戻ります）。

| 部品 | 無料枠 |
|---|---|
| Worker リクエスト | 1日10万件 |
| Durable Object リクエスト | 1日10万件、実行時間13,000GB秒、保存5GB |
| KV 読み | 1日10万件 |
| KV 書き込み・削除・list | 各1日1,000件（list は使いません） |

カード1枚で書くのは認証記録1件と文の数だけの音声です。
通常の使い方では上限には届きません。上限のエラー（429）が
出たら、叩き続けず止めてください。

## 安全の線

- 聞く合言葉と書き込み合言葉は別々で、どちらもハッシュだけを
  KVへ置きます。書き込み合言葉はカードへ渡しません。
- 合言葉には期限があります（既定12時間）。切れたカードは
  聞けなくなります。
- APIトークンと受け手の合言葉は、配布物・リポジトリ・
  チャットへ入れません。
