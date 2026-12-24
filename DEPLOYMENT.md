# CoVAGraph の配備と更新

> **評価実験中（2026-12-25 開始）は、この手順を実行しない。** 利用者が実験の終了を伝えるまで、エージェントは本番環境に一切触れない。テスト、動作確認、読み取りだけの操作も含む。実験で使う版はタグ `study-2026-12-25`。

Linux 1 台で運用する。既存のサーバーでは、[CoVAGraph](https://github.com/vdslab/CoVAGraph) の開発用の作業コピーを ~/develop/CoVAGraph に、本番環境を ~/cova に置く。公開先は https://cova.shirashoji.com 。Tunnel を通ると誰でもログイン画面に到達する。アカウントは運用者が作成する。

## 初回の準備

以下は新規環境で実行する。設定済みの秘密鍵と DB パスワードは更新時も引き継ぐ。

```bash
umask 077
mkdir -p ~/cova/{app,backups,secrets/tunnel}
cd ~/develop/CoVAGraph
git fetch origin main
git archive origin/main | tar -x -C ~/cova/app
cd ~/cova
test ! -e .env && {
  echo "SECRET_KEY=$(openssl rand -hex 48)"
  echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
  echo "TUNNEL_UID=$(id -u)"
  echo 'GOOGLE_APPLICATION_CREDENTIALS=../secrets/vertex.json'
  echo 'ADMIN_USERNAMES='
  echo 'VERTEX_PROJECT_ID=REPLACE_ME'
} > .env
```

.env の REPLACE_ME を Google Cloud のプロジェクト ID に置き換え、Vertex AI にアクセスできる本番用 ADC を ~/cova/secrets/vertex.json に置く。ファイルは所有者のみ読み取り可能にする。API と対象モデルをプロジェクトで有効にする。既定は Gemini Helium。コンテナからの IPv6 通信がタイムアウトする環境では DISABLE_CONTAINER_IPV6=1 を設定する。

Cloudflare にログイン済みの端末で初回のみ `cloudflared tunnel create cova` を実行する。生成された Tunnel 専用 JSON を ~/cova/secrets/tunnel/credentials.json に転送し、同じディレクトリに config.yml を置く。ファイルとディレクトリは TUNNEL_UID が読めるようにする。

```yaml
tunnel: <作成した UUID>
credentials-file: /etc/cloudflared/credentials.json
ingress:
  - hostname: cova.shirashoji.com
    service: http://web:80
  - service: http_status:404
```

## 管理者とモデル設定

`~/cova/.env` の `ADMIN_USERNAMES` に発行済みのユーザー名をカンマ区切りで設定する。管理者は全員の会話を閲覧できる。変更後は下記の cova 関数で `cova up -d --no-build backend` を実行し、コンテナを再作成する。

評価実験の期間は、`/admin/models` で実験に使う 1 つだけを Allow と Default にする。参加者は画面でモデルを選べるが、許可されていないモデルは選択肢に出ない。

初回保存までは `LLM_ALLOWED_MODELS` と環境の既定モデルを使う。未指定時の本番用許可リストには Claude Sonnet 5.6、Opus 5.5、Opus 5.6 も含む。Claude Fable 5.2 は含まないので、使うときは `/admin/models` で許可する。Sonnet 5.6 と Fable 5.2 は Model Garden で有効にするまで失敗し、Fable 5.2 は Opus 5.6 と同じくデータ共有の設定も要る。既存の環境変数はそのまま優先される。管理者でログインし、`/admin/models` で Allow と Default を選び Save changes を押すと、以後は DB の設定が優先される。List provider models は提供元の一覧を取得する。Test は短い推論を実行し、料金が発生する場合がある。

## 起動とアカウント発行

以降はサーバーで次の関数を定義して使う。

```bash
cd ~/cova/app
cova() {
  local app="$HOME/cova/app"
  local files=(-f "$app/compose.production.yml")
  if [ -e /dev/nvidia-uvm ] && [ -f "$app/compose.production.gpu.yml" ]; then
    files+=(-f "$app/compose.production.gpu.yml")
  fi
  docker compose --env-file "$HOME/cova/.env" "${files[@]}" "$@"
}
cova build
cova up -d --no-build --wait
curl -fsS http://127.0.0.1:18080/api/health
cova exec backend python -m app.create_user USERNAME
cova --profile public up -d --no-build --wait
```

USERNAME は利用者ごとに置き換える。パスワードはプロンプトで入力する。サーバーでビルド時にだけ名前解決が失敗する場合は、信頼済みのソースで次の 3 コマンドを cova build の代わりに実行する。

```bash
docker build --network host -t cova-backend -f backend/Dockerfile .
docker build --network host -t cova-networkx-api -f networkx-api/Dockerfile .
docker build --network host --target production --build-arg VITE_ALLOW_REGISTRATION=false -t cova-web frontend
```

GPU のあるサーバーでは、2 行目を次に置き換える。

```bash
docker build --network host --build-arg REQUIREMENTS_LOCK=requirements-gpu.lock -t cova-networkx-api:gpu -f networkx-api/Dockerfile .
```

初回のみ管理端末で `cloudflared tunnel route dns cova cova.shirashoji.com` を実行する。公開 URL でログインし、GraphML のアップロード、描画、チャットの逐次応答を確認する。障害時は `cova logs --tail 100 backend web tunnel` を確認する。ログには入力内容が含まれ得る。

### CSV でまとめて発行する

手元の端末で `users.csv`（UTF-8）を用意する。1 行目は見出しにする。パスワードを空にすると自動で生成する。ユーザー名は 1〜50 文字の半角英数字と `.` `_` `-`、パスワードは 8〜128 文字。

`language` の列は省略できる。`ja` か `en` を書き、列がないときや空のときは `ja` になる。

```csv
username,password,language
participant01,,ja
participant02,,en
```

手元の端末から、まず確認だけを行う。SERVER は ssh の接続先に置き換える。

```bash
ssh SERVER 'docker exec -i cova-backend-1 python -m app.create_users --dry-run' < users.csv
```

問題がなければ発行する。

```bash
(umask 077 && ssh SERVER 'docker exec -i cova-backend-1 python -m app.create_users' < users.csv > issued.csv)
```

誤りや登録済みの名前が 1 件でもあれば、誰も作らずに理由を表示する。`issued.csv` には平文のパスワードが入るので、リポジトリの外に置き、配布したら削除する。もう一度発行するときは出力先の名前を変える。同じ名前だと、前回の結果が上書きされる。

## GPU で分析を計算する

NVIDIA のドライバが入ったサーバーでは、上の `cova` 関数が `compose.production.gpu.yml` を重ね、networkx-api だけを GPU 版で動かす（ADR 0059）。NVIDIA Container Toolkit は要らない。ライブラリの場所は x86_64 の Ubuntu に合わせてある。起動後に次のログで確認する。

```bash
cova logs networkx-api | grep 'Graph backend'
```

`nx-cugraph (CUDA GPU)` と出れば GPU、`networkx (CPU)` なら CPU で計算している。CPU に固定するときは `~/cova/.env` に `GRAPH_BACKEND=cpu` を書き、`cova up -d --no-build networkx-api` を実行する。GPU のデバイスが見えないとコンテナは起動しない。そのときは `compose.production.yml` だけを指定し、CPU 版のイメージをビルドして起動する。

## 自動バックアップ

`backup` コンテナが 12 時間ごとに DB をダンプし、`~/cova/backups/auto-日時.dump` に保存する（ADR 0089）。前回から変更がなければ新しいファイルは作らない。新しい 60 個を残し、古い `auto-*.dump` から消す。手動で取ったダンプは消さない。

HDD にも控えを置くため、サーバーで一度だけ次を実行する。

```bash
mountpoint /mnt/data && mkdir -p /mnt/data/cova-backups && echo 'BACKUP_COPY_DIR=/mnt/data/cova-backups' >> ~/cova/.env
```

設定は `cova up -d --no-build backup` で反映する。動いているかは次で確認する。

```bash
cova ps backup
cova logs --tail 20 backup
```

`healthy` なら、直近の 13 時間以内に成功している。`unhealthy` のときはログの `ERROR` を見る。HDD がマウントされていないと、SSD には保存したうえでエラーにし、5 分ごとにやり直す。HDD をマウントし直したら `cova restart backup` を実行する。

すぐに取りたいとき（実験の直後など）は次を実行する。

```bash
cova exec backup bash /backup.sh once
```

間隔と残す数は、`~/cova/.env` の `BACKUP_INTERVAL_HOURS` と `BACKUP_KEEP` で変えられる。含まれるのは DB だけで、`~/cova/.env` と `~/cova/secrets` は含まれない。

## 手動更新とバックアップ

main の CI 成功を確認し、利用者と停止時間を調整する。新しいコードを別ディレクトリに展開し、旧版を残す。以下は同じ Bash セッションでエラーが出たら中断する。実行中の分析が終了してから Tunnel を停止する。

```bash
set -eo pipefail
umask 077
mountpoint /mnt/data
cd ~/develop/CoVAGraph
git fetch origin main
release=$(git rev-parse origin/main)
stamp=$(date +%Y%m%d-%H%M%S)
mkdir ~/cova/"$release"
git archive "$release" | tar -x -C ~/cova/"$release"
cd ~/cova
cova --profile public stop tunnel
cova stop web backend networkx-api
cova exec -T db pg_dump -U cova -Fc cova < /dev/null > "backups/$stamp.dump"
cova exec -T db pg_restore -l < "backups/$stamp.dump" > /dev/null
mv app "previous-$stamp"
mv "$release" app
cd app
cova build
cova up -d --no-build --wait
curl -fsS http://127.0.0.1:18080/api/health
cova --profile public up -d --no-build --wait
```

`< /dev/null` は省かない。`cova exec -T` は標準入力を読むので、まとめて貼り付けたり `ssh SERVER 'bash -s'` に渡したりすると、続きのコマンドが読み捨てられ、公開が止まったまま終わる。

起動時に Alembic が DB を移行する。更新後は初回と同じ動作確認を行う。

続けて、同じ Bash セッションでバックアップをサーバーの HDD（`/mnt/data`）にコピーする。`~/cova/backups` は SSD にあるので、SSD が故障しても HDD の控えから復元できる。`cmp` が何も表示せずに終われば、内容は一致している。

```bash
mountpoint /mnt/data
mkdir -p /mnt/data/cova-backups
cp ~/cova/backups/"$stamp.dump" /mnt/data/cova-backups/
sync -f /mnt/data/cova-backups
cmp ~/cova/backups/"$stamp.dump" /mnt/data/cova-backups/"$stamp.dump"
```

`mountpoint` が失敗したときは HDD がマウントされていない。そのままコピーすると SSD に書き込まれるので、マウントしてからやり直す。控えに含まれるのは DB だけで、`~/cova/.env` と `~/cova/secrets` は含まれない。

## 復元

更新前の stamp を指定する。自動バックアップから戻すときは、`backups/$stamp.dump` を `backups/auto-日時.dump` に読み替える。`~/cova/backups` にダンプがなければ、`/mnt/data/cova-backups` から同じ名前のファイルをコピーしておく。旧 DB を残し、別の DB に復元して内容を確認してから名前を切り替える。復元時点より後の変更は切り替え先には含まれない。

```bash
set -eo pipefail
cd ~/cova
cova --profile public stop tunnel
cova stop web backend networkx-api backup
cova exec -T db createdb -U cova cova_restore < /dev/null
cova exec -T db pg_restore -U cova --exit-on-error -d cova_restore < "backups/$stamp.dump"
cova exec -T db psql -U cova -d cova_restore -c 'SELECT count(*) FROM chats' < /dev/null
```

件数を確認し、cova_previous が未使用であることを確認してから実行する。

```bash
cova exec -T db psql -U cova -d postgres -v ON_ERROR_STOP=1 <<'SQL'
BEGIN;
ALTER DATABASE cova RENAME TO cova_previous;
ALTER DATABASE cova_restore RENAME TO cova;
COMMIT;
SQL
mv app "failed-$(date +%Y%m%d-%H%M%S)"
mv "previous-$stamp" app
cd app
cova build
cova --profile public up -d --no-build --wait
```
