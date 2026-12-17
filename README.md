# LostItemBoard — 施設内の忘れ物・落とし物管理

[![CI](https://github.com/monou-jp/LostItemBoard/actions/workflows/ci.yml/badge.svg)](https://github.com/monou-jp/LostItemBoard/actions/workflows/ci.yml)
[![License: AGPL-3.0-or-later](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue.svg)](LICENSING.md)

病院・診療所・介護施設をはじめ、オフィスビル、商業施設、学校、公共施設などで、
受付に届いた忘れ物・落とし物を **登録 → 保管 → 返却／警察提出／廃棄** まで管理する軽量な Web アプリです。

- 施設内のサーバー（WSGI）、Docker、既存の Apache に **CGI** として置くだけ、のどれでも動きます
- データは SQLite ファイル 1 つ。外部クラウド・外部 CDN に依存しません（閉域網でも表示が崩れません）
- 持ち主の氏名などを **原則 DB に保存しない** 設計（返却時の氏名・署名は印刷した受領書に記入）

**デモ:** https://liboard.monou.jp/ （レンタルサーバーの CGI で動作。数時間ごとにサンプルデータへ戻ります。写真のアップロードとバックアップは無効）

![ホーム画面](docs/asset/img/ss_dashboard.webp)

*English summary: LostItemBoard is a lightweight lost-and-found management web app for hospitals, offices, schools and other facilities in Japan (UI is Japanese only). It runs on Python 3.9+ with SQLite, as WSGI, CGI or Docker. Licensed under AGPL-3.0-or-later; a commercial license is also available.*

---

## できること

| 場面 | 機能 |
|---|---|
| 届いたとき | スマホのカメラで写真を撮ってそのまま登録（位置情報などの撮影情報は自動で除去）。管理番号（例 `26-0012`）を自動採番。「登録してラベル印刷」で荷札・ラベルをすぐ出力 |
| 保管中 | **警察への提出期限**（遺失物法：原則1週間）と施設の保管期限を自動計算し、近い物・超過した物をホームに表示。保管場所の移動履歴 |
| 持ち主から問い合わせ | 電話・窓口の問い合わせを登録すると、保管中の物から **候補を自動で探す**（カテゴリ・日付・特徴・場所で照合）。後から登録された物にも「関連しそうな問い合わせ」を表示 |
| 返却 | 本人確認の方法（免許証など）だけを記録し、**受領書を印刷**して署名をもらう |
| 警察へ提出 | 一覧で複数選んで **警察提出用の拾得物件一覧** を印刷（現金合計・拾得者の権利欄つき）。受理番号の記録 |
| 廃棄 | 承認フロー（職員が申請 → 承認者が承認）を ON/OFF |
| 来訪者向け | ログイン不要の **公開ページ**（任意）。貴重品は品名を伏せてカテゴリのみ表示。問い合わせフォーム（ボット対策つき）、掲示用 QR ポスター印刷 |
| 管理 | ユーザー管理（管理者／承認者／職員）、操作ログ（CSV 出力）、月別・カテゴリ別・場所別の集計、CSV 出力、DB バックアップのダウンロード |
| 個人情報 | 完了した問い合わせの連絡先・連絡先メモを一定日数後に自動消去、処理済み物品の写真の自動削除（任意） |

施設の種類（医療機関・介護施設／オフィス・商業施設／学校・公共施設／汎用）を初期設定で選ぶと、カテゴリと場所の初期値が入ります。

<details><summary>画面イメージ</summary>

| 物品一覧 | 物品詳細 | 問い合わせ照合 |
|---|---|---|
| ![](docs/asset/img/ss_items.webp) | ![](docs/asset/img/ss_item.webp) | ![](docs/asset/img/ss_inquiry.webp) |
| **ラベル印刷** | **警察提出用一覧** | **集計** |
| ![](docs/asset/img/ss_labels.webp) | ![](docs/asset/img/ss_police.webp) | ![](docs/asset/img/ss_stats.webp) |

</details>

## 動作環境

- Python 3.9 以上（3.13 で動作確認）
- ライブラリ: `bottle>=0.13`, `peewee`, `Jinja2`, `qrcode`、任意で `Pillow`（写真の縮小・撮影情報の除去）
- ブラウザ: Chrome / Edge / Safari / Firefox の最新版。スマートフォン対応

---

## まず試す（5 分）

### Python で動かす

```bash
git clone https://github.com/monou-jp/LostItemBoard.git
cd LostItemBoard
python -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py                     # http://127.0.0.1:8088/
```

ブラウザで http://127.0.0.1:8088/ を開くと **初期設定画面**（施設名・施設の種類・最初の管理者）になります。

サンプルデータで触ってみたい場合は、起動前に次を実行します（DB を作り直します）。

```bash
python manage.py demo             # admin / demo-admin などのデモ用ユーザーが作られます
```

### Docker で動かす

```bash
git clone https://github.com/monou-jp/LostItemBoard.git
cd LostItemBoard
docker compose up -d              # http://localhost:8088/
```

データは Docker のボリューム `lib-data` に保存されます。

## 本番で使う

設置方法ごとの手順は **[docs/install.md](docs/install.md)** にまとめています。

| 設置方法 | 向いている環境 |
|---|---|
| [WSGI（waitress / gunicorn / Apache mod_wsgi）](docs/install.md#a-wsgi-サーバーで動かす) | 院内・社内のサーバー、利用者が多い施設 |
| [Docker](docs/install.md#b-docker-で動かす) | Docker が使えるサーバー |
| [CGI（Apache・レンタルサーバー）](docs/install.md#c-apache-に-cgi-として置くレンタルサーバー含む) | 既存の Apache、レンタルサーバー、小〜中規模 |

> **インターネットから見える場所に置く場合は、必ず [docs/security.md](docs/security.md) を確認してください。**
> HTTPS 化、初期設定キー（`setup_token`）、データフォルダの配置などを説明しています。

## ドキュメント

| | |
|---|---|
| [docs/install.md](docs/install.md) | インストール・設置（WSGI / Docker / CGI）、アップデート |
| [docs/configuration.md](docs/configuration.md) | `config.ini`・環境変数、画面から変える運用設定 |
| [docs/operations.md](docs/operations.md) | 日々の運用、バックアップと復元、管理コマンド、遺失物法との関係 |
| [docs/security.md](docs/security.md) | セキュリティの仕組みと、安全に運用するための設定 |
| [CHANGELOG.md](CHANGELOG.md) | 変更履歴 |

## ライセンス

LostItemBoard は **デュアルライセンス** です。

- **オープンソース版:** [GNU Affero General Public License v3.0 以降（AGPL-3.0-or-later）](LICENSE)。
  無償で利用・改変できます。改変したものをネットワーク越しに他者へ使わせる場合は、改変後のソースコードの公開が必要です
- **商用ライセンス:** ソースコードの公開を条件としないライセンスを有償で提供しています。https://monou.jp/ へご相談ください

詳しくは [LICENSING.md](LICENSING.md) を、同梱・依存ソフトウェアのライセンスは [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) をご覧ください。

## 貢献

不具合報告・要望・Pull Request を歓迎します。Pull Request の前に [CONTRIBUTING.md](CONTRIBUTING.md) をお読みください。
デュアルライセンスを維持するため、[コントリビューターライセンス契約（CLA）](CLA.md) への同意をお願いしています。

脆弱性は公開の Issue ではなく、[SECURITY.md](SECURITY.md) の手順で報告してください。

## 開発元・カスタマイズ

門王（monou.jp）— 医療機関の情報システム管理経験をもとに、施設向けの業務システムを開発しています。
自施設向けの項目追加、院内システムとの連携、設置作業、商用ライセンスのご相談は https://monou.jp/ からどうぞ。
