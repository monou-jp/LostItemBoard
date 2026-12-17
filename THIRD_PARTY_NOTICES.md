# サードパーティのソフトウェア

## 同梱しているもの（`static/vendor/`）

| 名称 | バージョン | ライセンス | 場所 |
|---|---|---|---|
| [Bootstrap](https://getbootstrap.com/) | 5.3.3 | MIT | `static/vendor/bootstrap/`（ライセンス文: `LICENSE`） |
| [Bootstrap Icons](https://icons.getbootstrap.com/) | 1.11.3 | MIT | `static/vendor/bootstrap-icons/`（ライセンス文: `LICENSE`） |

## インストール時に取得するもの（`requirements.txt`）

| 名称 | ライセンス | 用途 |
|---|---|---|
| [Bottle](https://bottlepy.org/) | MIT | Web フレームワーク |
| [peewee](https://github.com/coleifer/peewee) | MIT | データベース（SQLite） |
| [Jinja2](https://jinja.palletsprojects.com/) | BSD-3-Clause | テンプレート |
| [qrcode](https://github.com/lincolnloop/python-qrcode) | BSD-3-Clause | QR コード |
| [Pillow](https://python-pillow.org/)（任意） | MIT-CMU（HPND） | 写真の縮小・撮影情報の除去 |
| [waitress](https://github.com/Pylons/waitress)（任意・Docker） | ZPL-2.1 | WSGI サーバー |

開発・テストのみで使うもの: pytest（MIT）、WebTest（MIT）

いずれも許容型（permissive）ライセンスであり、AGPL-3.0-or-later 版・商用ライセンス版のどちらとも組み合わせて利用できます。
画面のフォントは利用者の端末にインストールされているもの（BIZ UDPゴシックなど）を使い、フォントファイルは同梱していません。
