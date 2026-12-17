# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""画面表示用の区分値と日本語ラベル"""
from collections import OrderedDict

# 物品の状態
STATUS = OrderedDict([
    ("stored", {"label": "保管中", "color": "stored", "icon": "bi-box-seam", "open": True}),
    ("police_pending", {"label": "警察提出待ち", "color": "pending", "icon": "bi-hourglass-split", "open": True}),
    ("disposal_pending", {"label": "廃棄承認待ち", "color": "pending", "icon": "bi-hourglass-split", "open": True}),
    ("returned", {"label": "返却済", "color": "returned", "icon": "bi-person-check", "open": False}),
    ("police_submitted", {"label": "警察提出済", "color": "police", "icon": "bi-building-check", "open": False}),
    ("disposed", {"label": "廃棄済", "color": "disposed", "icon": "bi-trash3", "open": False}),
])
OPEN_STATUSES = [k for k, v in STATUS.items() if v["open"]]
CLOSED_STATUSES = [k for k, v in STATUS.items() if not v["open"]]
PENDING_STATUSES = ["police_pending", "disposal_pending"]

ROLES = OrderedDict([
    ("admin", "管理者"),
    ("approver", "承認者"),
    ("staff", "職員"),
])

FINDER_TYPES = OrderedDict([
    ("staff", "職員"),
    ("visitor", "来訪者・利用者"),
    ("other", "その他・不明"),
])

FINDER_RIGHTS = OrderedDict([
    ("unknown", "未確認"),
    ("waive", "すべての権利を放棄"),
    ("claim", "権利を主張（報労金・所有権など）"),
])

VERIFY_METHODS = [
    "運転免許証",
    "マイナンバーカード",
    "健康保険証・資格確認書",
    "診察券・会員証など",
    "特徴の聞き取りで確認",
    "その他",
]

INQUIRY_STATUS = OrderedDict([
    ("new", {"label": "未対応", "color": "pending"}),
    ("searching", {"label": "照合中", "color": "stored"}),
    ("found", {"label": "該当あり", "color": "returned"}),
    ("closed", {"label": "完了", "color": "disposed"}),
])
INQUIRY_CHANNELS = OrderedDict([
    ("web", "公開ページ"),
    ("phone", "電話"),
    ("counter", "窓口"),
    ("other", "その他"),
])

AUDIT_ACTIONS = {
    "login": "ログイン",
    "login_failed": "ログイン失敗",
    "logout": "ログアウト",
    "setup": "初期設定",
    "create_item": "物品登録",
    "update_item": "物品編集",
    "delete_item": "物品削除",
    "change_status": "状態変更",
    "return_item": "返却",
    "move_storage": "保管場所移動",
    "add_photo": "写真追加",
    "delete_photo": "写真削除",
    "print": "印刷",
    "export_csv": "CSV出力",
    "update_settings": "設定変更",
    "manage_master": "マスタ変更",
    "manage_user": "ユーザー管理",
    "change_password": "パスワード変更",
    "create_inquiry": "問い合わせ登録",
    "update_inquiry": "問い合わせ更新",
    "purge": "期限切れデータ削除",
    "backup": "バックアップ",
}

# 初期データのプリセット（セットアップ画面で選択）
PRESETS = OrderedDict([
    ("medical", {
        "label": "医療機関・介護施設",
        "categories": [
            ("現金・財布", 1, True), ("カード・診察券類", 1, True), ("スマートフォン・電子機器", 1, True),
            ("鍵", 1, True), ("眼鏡・補聴器・入れ歯", 0, True), ("杖・歩行補助具", 0, True),
            ("衣類・帽子", 0, True), ("傘", 0, True), ("書類・お薬手帳", 1, True), ("その他", 0, True),
        ],
        "found": ["正面玄関・風除室", "外来待合", "会計・受付", "検査室前", "病棟（デイルーム）", "売店・食堂", "トイレ", "駐車場"],
        "storage": ["受付金庫", "事務室保管棚", "防災センター"],
    }),
    ("office", {
        "label": "オフィス・商業施設",
        "categories": [
            ("現金・財布", 1, True), ("カード類", 1, True), ("スマートフォン・電子機器", 1, True),
            ("鍵", 1, True), ("アクセサリー・時計", 1, True), ("衣類・帽子", 0, True),
            ("傘", 0, True), ("書類・本", 0, True), ("その他", 0, True),
        ],
        "found": ["エントランス", "エレベーターホール", "会議室", "休憩室", "トイレ", "駐車場", "テナント共用部"],
        "storage": ["受付カウンター", "防災センター", "総務部保管庫"],
    }),
    ("school", {
        "label": "学校・公共施設",
        "categories": [
            ("現金・財布", 1, True), ("カード・定期券", 1, True), ("スマートフォン・電子機器", 1, True),
            ("鍵", 1, True), ("文房具", 0, True), ("衣類・帽子", 0, True), ("体操服・上履き", 0, True),
            ("傘", 0, True), ("水筒・弁当箱", 0, True), ("その他", 0, True),
        ],
        "found": ["正面玄関", "体育館", "グラウンド", "図書室", "ホール", "トイレ", "駐輪場"],
        "storage": ["事務室", "職員室"],
    }),
    ("generic", {
        "label": "汎用（最小構成）",
        "categories": [
            ("貴重品", 1, True), ("電子機器", 1, True), ("衣類", 0, True), ("傘", 0, True), ("その他", 0, True),
        ],
        "found": ["館内", "屋外・駐車場"],
        "storage": ["事務室"],
    }),
])
