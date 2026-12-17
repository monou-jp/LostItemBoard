# セキュリティポリシー

LostItemBoard は医療機関・介護施設などで、落とし物と問い合わせ者の連絡先を扱います。
脆弱性の報告にご協力ください。

## 報告の方法

**公開の Issue には書かないでください。** 次のいずれかの方法で非公開で報告してください。

1. GitHub の [Security Advisories（Report a vulnerability）](https://github.com/monou-jp/LostItemBoard/security/advisories/new)
2. https://monou.jp/ の問い合わせ窓口（件名に「LostItemBoard 脆弱性」と記載）

可能であれば次の情報を含めてください。

- 影響を受けるバージョン（画面下部に表示）と動作方式（CGI / WSGI / Docker）
- 再現手順、または概念実証（PoC）
- 想定される影響（情報漏えい、なりすまし、改ざんなど）

## 対応

- 受領の連絡: 原則 5 営業日以内
- 修正と公開: 深刻度に応じて調整し、修正版の公開後に Advisory で公表します
- 報告者のお名前（希望される場合）を Advisory と CHANGELOG に記載します

公開デモ（https://liboard.monou.jp/）は検証に使っていただいて構いませんが、
サービス妨害（大量アクセスなど）や他の利用者の妨げになる行為はご遠慮ください。

## サポート対象

| バージョン | セキュリティ修正 |
|---|---|
| 2.x（最新） | ○ |
| 1.x | ×（データが保存されない不具合があるため、2.x へ移行してください） |

## 運用者の方へ

安全に運用するための設定は [docs/security.md](docs/security.md) にまとめています。
特にインターネットに公開する場合は、HTTPS 化と `setup_token` の設定を行ってください。
