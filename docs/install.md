# インストールと設置

LostItemBoard は次の 3 通りで動かせます。どれでも機能は同じです。

| | WSGI | Docker | CGI |
|---|---|---|---|
| 応答速度 | 速い（常駐） | 速い（常駐） | 1 リクエストごとに Python を起動（目安 0.2〜0.4 秒） |
| 機能 | すべて | すべて | **すべて使えます**（定期処理はアクセス時に自動実行するため cron 不要） |
| 向いている環境 | 院内・社内サーバー | Docker が使えるサーバー | 既存の Apache、レンタルサーバー、小〜中規模 |

共通の前提:

- Python 3.9 以上（Docker の場合は不要）
- データ（DB・写真・秘密鍵）は既定で `data/` に保存されます。場所は [設定](configuration.md) で変えられます
- 初回アクセス時に **初期設定画面**（施設名・施設の種類・最初の管理者の作成）が表示されます。
  インターネットから見える場所に置く場合は、先に `setup_token` を設定してください（[security.md](security.md#初期設定画面の保護)）

---

## A. WSGI サーバーで動かす

```bash
git clone https://github.com/monou-jp/LostItemBoard.git /opt/lostitemboard
cd /opt/lostitemboard
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt waitress
cp config.sample.ini config.ini     # 任意。必要な項目だけ編集
```

### waitress（Windows / Linux 共通）

```bash
waitress-serve --listen=0.0.0.0:8088 wsgi:application
```

`python run.py --host 0.0.0.0 --port 8088 --server waitress` でも同じです。

### gunicorn（Linux）

```bash
pip install gunicorn
gunicorn -w 2 -b 0.0.0.0:8088 wsgi:application
```

SQLite を使うため、ワーカー数は 2〜4 程度で十分です。

### systemd で常駐させる（Linux）

`/etc/systemd/system/lostitemboard.service`:

```ini
[Unit]
Description=LostItemBoard
After=network.target

[Service]
User=lostitemboard
WorkingDirectory=/opt/lostitemboard
ExecStart=/opt/lostitemboard/.venv/bin/waitress-serve --listen=127.0.0.1:8088 wsgi:application
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo useradd --system --home /opt/lostitemboard lostitemboard
sudo chown -R lostitemboard /opt/lostitemboard/data
sudo systemctl enable --now lostitemboard
```

### Windows のタスクスケジューラ / サービスで常駐させる

タスクスケジューラで「コンピューターの起動時」に次を実行するタスクを登録するのが手軽です。

```
C:\lostitemboard\.venv\Scripts\waitress-serve.exe --listen=0.0.0.0:8088 wsgi:application
```

（「開始」フォルダに `C:\lostitemboard` を指定します）

### リバースプロキシ（nginx / Apache）の後ろに置く

HTTPS 化や、既存の Web サーバーの下（例: `https://intra.example.jp/lost/`）で動かす場合の例です。

nginx:

```nginx
location /lost/ {
    proxy_pass http://127.0.0.1:8088/;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Host $host;
    client_max_body_size 100m;
}
```

この場合は `config.ini` を次のようにします。

```ini
[app]
base_path = /lost
public_url = https://intra.example.jp/lost

[security]
trust_proxy_headers = true
```

> `trust_proxy_headers = true` は **プロキシ経由でしかアクセスできない** 構成（アプリは `127.0.0.1` で待ち受けるなど）のときだけ設定してください。

### Apache + mod_wsgi

```apache
WSGIDaemonProcess lostitemboard python-home=/opt/lostitemboard/.venv python-path=/opt/lostitemboard
WSGIScriptAlias /lost /opt/lostitemboard/wsgi.py process-group=lostitemboard
<Directory /opt/lostitemboard>
    <Files wsgi.py>
        Require all granted
    </Files>
</Directory>
Alias /lost/static /opt/lostitemboard/static
<Directory /opt/lostitemboard/static>
    Require all granted
</Directory>
```

URL の先頭パス（`/lost`）は自動で判定されます。

---

## B. Docker で動かす

```bash
git clone https://github.com/monou-jp/LostItemBoard.git
cd LostItemBoard
docker compose up -d
```

http://localhost:8088/ を開くと初期設定画面になります。

- データは名前付きボリューム `lib-data`（コンテナ内 `/data`）に保存されます
- 設定は `compose.yaml` の `environment` に環境変数（`LIB_<セクション>_<キー>`）で書きます。例:
  ```yaml
  environment:
    LIB_SECURITY_SETUP_TOKEN: "長いランダムな文字列"
    LIB_APP_PUBLIC_URL: "https://lost.example.jp"
  ```
- HTTPS はリバースプロキシ（nginx、Caddy など）で終端してください。その場合は `LIB_SECURITY_TRUST_PROXY_HEADERS: "true"` も設定します
- 管理コマンドは `docker compose exec lostitemboard python manage.py <コマンド>` で実行できます

---

## C. Apache に CGI として置く（レンタルサーバー含む）

1. ファイル一式を公開ディレクトリにアップロードします（例: `public_html/lost/`）。
   `git clone` でも、GitHub の「Download ZIP」を展開してアップロードしても構いません
2. ライブラリを入れます（レンタルサーバーでは `--user`）
   ```bash
   pip3 install --user -r requirements.txt
   ```
3. `index.py` の 1 行目をサーバーの Python に合わせ、実行権限を付けます
   ```bash
   which python3        # 例: /usr/bin/python3.11
   chmod 755 index.py
   ```
   > Windows で編集した場合は、改行コードが **LF** のままか確認してください（CRLF だと 500 エラーになります）
4. `data/` フォルダを Web サーバーから書き込める状態にします（多くのレンタルサーバーではそのままで可。院内の Apache なら `chown www-data data`）
5. 同梱の `.htaccess` がそのまま使えます。`https://example.jp/lost/` を開くと初期設定画面になります

`.htaccess` がしていること:

- `.py` を CGI として実行し、`index.py` を URL から隠す（mod_rewrite）
- `config.ini`・DB・秘密鍵・`lostitemboard/`・`templates/`・`data/`・`.git/` などへの直接アクセスを拒否（各フォルダにも `.htaccess` あり）
- `static/` は Apache が直接配信（CGI を起動しないので軽い）

mod_rewrite が使えない場合は `.htaccess` の `<IfModule mod_rewrite.c>` ブロックを削除し、
`https://example.jp/lost/index.py/` でアクセスしてください。URL は自動判定されます。

> **データの置き場所:** 可能であれば公開ディレクトリの外に置いてください。
> `config.ini` に `[app] data_dir = /home/ユーザー名/lostitemboard-data` のように指定できます。

> **nginx など Apache 以外で静的配信する場合:** `.htaccess` は効きません。
> `config.ini`、`data/`、`lostitemboard/`、`templates/`、`.git/` に外部からアクセスできないよう、Web サーバー側で必ず拒否してください。

### CGI で起動しないとき

- 500 エラー: `index.py` の 1 行目（Python のパス）、実行権限（755）、改行コード（LF）を確認
- 「起動に失敗しました」と表示される: 表示されたメッセージ（多くはライブラリ不足）を確認し、`pip3 install --user -r requirements.txt` を実行
- 詳細を表示したい場合は一時的に `.htaccess` に `SetEnv LIB_DEBUG true` を追記（確認後は必ず削除）

---

## アップデート

1. **バックアップを取ります**（[operations.md](operations.md#バックアップ)）
2. ファイルを新しいものに置き換えます（`git pull`、または ZIP を展開して上書き）。
   `config.ini` と `data/` は上書きしないでください
3. `pip install -r requirements.txt` で依存ライブラリを更新します
4. WSGI / Docker の場合はプロセスを再起動します（`docker compose up -d --build`）

DB の構造が変わった場合も、起動時に自動で列が追加されます（手作業のマイグレーションは不要です）。
変更点は [CHANGELOG.md](../CHANGELOG.md) を確認してください。

## アンインストール

フォルダ（とデータフォルダ）を削除するだけです。Docker の場合は `docker compose down -v`（`-v` でデータも削除）。
