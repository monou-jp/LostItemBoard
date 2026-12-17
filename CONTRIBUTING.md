# 貢献ガイド

LostItemBoard への関心をお寄せいただきありがとうございます。
不具合の報告、機能の要望、ドキュメントの改善、Pull Request を歓迎します。

## はじめに必ずお読みください: ライセンスと CLA

LostItemBoard は **AGPL-3.0-or-later と商用ライセンスのデュアルライセンス** で提供しています（[LICENSING.md](LICENSING.md)）。
そのため、Pull Request を取り込む前に [コントリビューターライセンス契約（CLA）](CLA.md) への同意をお願いしています。

- 同意すると、管理者（門王 / monou.jp）があなたの貢献を AGPL に加えて **商用ライセンス（ソースコードの公開を条件としないライセンス）でも提供できる** ようになります
- 貢献の **著作権はあなたに残ります**。管理者は取り込んだ貢献をオープンソース版でも公開し続けます
- 同意は GitHub アカウントごとに 1 回です。初めて Pull Request を作ると CLA Assistant が案内するので、同意文をコメントしてください
- 勤務先の業務として作成したコードは、勤務先の許可を得てから提出してください
- 他のプロジェクトのコードを含める場合は、出典とライセンスを Pull Request に明記してください（AGPL や GPL などのコピーレフトのコードは、商用ライセンスと両立しないため取り込めません）

CLA に同意いただけない場合でも、Issue での不具合報告や要望は歓迎します。

## Issue

- **脆弱性は公開の Issue に書かないでください。** [SECURITY.md](SECURITY.md) の手順で非公開で報告してください
- 実際の利用者の氏名・連絡先・写真など、個人情報を含むスクリーンショットやデータを貼らないでください
- 不具合は「バージョン（画面下部）」「CGI / WSGI / Docker の別」「再現手順」があると助かります

## 開発環境

```bash
git clone https://github.com/monou-jp/LostItemBoard.git
cd LostItemBoard
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python manage.py demo           # サンプルデータを作る（任意）
python run.py --dev             # http://127.0.0.1:8088/ （自動リロード）
python -m pytest                # テスト
```

## 実装の方針

- **依存を増やさない**: レンタルサーバーの CGI でも動くことを重視しています。新しいライブラリが必要な場合は、先に Issue で相談してください
- **外部 CDN を使わない**: 閉域網（院内ネットワーク）でも表示が崩れないよう、CSS・JS・フォントは同梱します
- **インラインスクリプトを書かない**: Content-Security-Policy で `script-src 'self'` にしています。`onclick=` などは使わず、`static/js/app.js` に `data-*` 属性で書いてください
- **個人情報を増やさない**: 持ち主の氏名などを DB に保存する機能は慎重に検討します。保存する場合は保持期限と削除の仕組みもセットで
- **CGI と WSGI の両方で動くこと**: 常駐プロセスやバックグラウンドスレッドを前提にしない（定期処理はアクセス時に実行）
- 業務ロジックは `services.py`、画面と URL は `web.py`、文言は日本語で統一
- DB の列を追加した場合は `models.py` の `SCHEMA_VERSION` を上げてください（起動時に自動で列が追加されます）
- 変更にはテストを付けてください（`tests/`）

## Pull Request

1. `main` からブランチを作成
2. 変更とテストを追加し、`python -m pytest` が通ることを確認
3. 画面を変更した場合はスクリーンショットを添付
4. 利用者に影響がある変更は `CHANGELOG.md` の「未リリース」に追記
5. Pull Request のテンプレートのチェック項目（CLA への同意を含む）を確認

新しいソースファイルの先頭には次のヘッダーを付けてください。

```python
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
```
