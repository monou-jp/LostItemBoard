# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""データモデル (Peewee / SQLite)"""
import datetime

from peewee import (
    BooleanField, CharField, DatabaseProxy, DateField, DateTimeField, ForeignKeyField,
    IntegerField, Model, SqliteDatabase, TextField,
)

db = DatabaseProxy()

# スキーマを変更したら上げる。起動時に PRAGMA user_version と比較して自動で列追加する。
SCHEMA_VERSION = 2


class BaseModel(Model):
    class Meta:
        database = db


class User(BaseModel):
    username = CharField(unique=True)
    display_name = CharField(default="")
    password_hash = CharField()
    role = CharField(default="staff")  # admin / approver / staff
    is_active = BooleanField(default=True)
    session_version = IntegerField(default=1)  # パスワード変更で既存セッションを無効化
    last_login_at = DateTimeField(null=True)
    created_at = DateTimeField(default=datetime.datetime.now)

    @property
    def name(self):
        return self.display_name or self.username

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_approver(self):
        return self.role in ("admin", "approver")


class Category(BaseModel):
    name = CharField()
    retention_days = IntegerField(null=True)  # 空なら標準保管期間
    is_valuable = BooleanField(default=False)  # 貴重品扱い（強調表示・公開ページで品名を伏せる）
    is_public = BooleanField(default=True)  # 公開ページに表示するか
    police_required = BooleanField(default=True)  # 警察提出期限の対象か
    sort_order = IntegerField(default=0)
    is_active = BooleanField(default=True)


class Location(BaseModel):
    name = CharField()
    is_found = BooleanField(default=True)  # 発見場所として選択可
    is_storage = BooleanField(default=False)  # 保管場所として選択可
    sort_order = IntegerField(default=0)
    is_active = BooleanField(default=True)


class AppConfig(BaseModel):
    """画面から変更できる運用設定（1行のみ）"""
    facility_name = CharField(default="")
    ui_notice_text = TextField(default="持ち主の氏名・連絡先などの個人情報は、必要な場合を除き入力しないでください。")
    control_no_prefix = CharField(default="")
    default_retention_days = IntegerField(default=90)
    alert_before_days = IntegerField(default=7)
    police_deadline_enabled = BooleanField(default=True)
    police_deadline_days = IntegerField(default=7)
    enable_approval_for_disposal = BooleanField(default=True)
    enable_approval_for_police = BooleanField(default=False)
    enable_contact_memo = BooleanField(default=False)
    include_contact_in_csv = BooleanField(default=False)
    enable_photos = BooleanField(default=True)
    max_photos_per_item = IntegerField(default=6)
    photo_max_px = IntegerField(default=1600)
    enable_print_views = BooleanField(default=True)
    enable_qr = BooleanField(default=True)
    print_header_text = TextField(null=True)
    label_layout = CharField(default="62x29")
    # 公開ページ
    public_enabled = BooleanField(default=False)
    public_intro = TextField(default="当施設でお預かりしている落とし物の一部を掲載しています。お心当たりの方は下のフォームからお問い合わせいただくか、受付窓口までお越しください。")
    public_contact_text = TextField(default="受付窓口（平日 9:00〜17:00）")
    public_show_location = BooleanField(default=True)
    public_days = IntegerField(default=60)  # 発見から何日以内の物を掲載するか
    public_inquiry_enabled = BooleanField(default=True)
    # 個人情報の保持
    inquiry_contact_retention_days = IntegerField(default=30)  # 完了した問い合わせの連絡先を消すまでの日数
    purge_closed_after_days = IntegerField(default=0)  # 完了した物品の写真を消すまでの日数 (0=しない)
    last_purge_at = DateTimeField(null=True)


class LostItem(BaseModel):
    control_no = CharField(unique=True, null=True)
    found_on = DateField()
    found_time = CharField(null=True)  # HH:MM
    found_location = ForeignKeyField(Location, backref="found_items")
    found_location_detail = CharField(null=True)
    category = ForeignKeyField(Category, backref="items")
    title = CharField()
    description = TextField(null=True)
    cash_amount = IntegerField(null=True)
    is_valuable = BooleanField(default=False)
    finder_type = CharField(default="staff")
    finder_rights = CharField(default="unknown")
    storage_location = ForeignKeyField(Location, backref="stored_items")
    status = CharField(default="stored", index=True)
    is_public = BooleanField(default=True)
    public_title = CharField(null=True)
    note_internal = TextField(null=True)
    contact_memo = TextField(null=True)
    requested_at = DateTimeField(null=True)
    requested_by = ForeignKeyField(User, null=True, backref="+")
    returned_at = DateTimeField(null=True)
    returned_by = ForeignKeyField(User, null=True, backref="+")
    return_verification = CharField(null=True)
    return_note = TextField(null=True)
    police_submitted_at = DateTimeField(null=True)
    police_receipt_no = CharField(null=True)
    disposed_at = DateTimeField(null=True)
    closed_at = DateTimeField(null=True)
    created_by = ForeignKeyField(User, null=True, backref="created_items")
    updated_by = ForeignKeyField(User, null=True, backref="updated_items")
    created_at = DateTimeField(default=datetime.datetime.now)
    updated_at = DateTimeField(default=datetime.datetime.now)


class ItemPhoto(BaseModel):
    item = ForeignKeyField(LostItem, backref="photos", on_delete="CASCADE")
    file_name = CharField()  # upload_dir からの相対パス
    original_name = CharField(default="")
    content_type = CharField(default="image/jpeg")
    size_bytes = IntegerField(default=0)
    created_at = DateTimeField(default=datetime.datetime.now)


class ItemStatusLog(BaseModel):
    item = ForeignKeyField(LostItem, backref="status_logs", on_delete="CASCADE")
    from_status = CharField()
    to_status = CharField()
    changed_by = ForeignKeyField(User, null=True)
    changed_at = DateTimeField(default=datetime.datetime.now)
    note = TextField(null=True)


class ItemMovementLog(BaseModel):
    item = ForeignKeyField(LostItem, backref="movement_logs", on_delete="CASCADE")
    from_location = ForeignKeyField(Location, null=True, backref="+")
    to_location = ForeignKeyField(Location, backref="+")
    moved_by = ForeignKeyField(User, null=True)
    moved_at = DateTimeField(default=datetime.datetime.now)
    note = TextField(null=True)


class Inquiry(BaseModel):
    """落とし主からの問い合わせ（探し物の届出）"""
    channel = CharField(default="web")
    lost_on = DateField(null=True)
    lost_place = CharField(null=True)
    category = ForeignKeyField(Category, null=True, backref="inquiries")
    description = TextField()
    contact = TextField(null=True)  # 個人情報: 完了後に自動消去
    status = CharField(default="new", index=True)
    matched_item = ForeignKeyField(LostItem, null=True, backref="inquiries", on_delete="SET NULL")
    staff_note = TextField(null=True)
    handled_by = ForeignKeyField(User, null=True, backref="+")
    ip_addr = CharField(null=True)
    created_at = DateTimeField(default=datetime.datetime.now)
    updated_at = DateTimeField(default=datetime.datetime.now)
    closed_at = DateTimeField(null=True)
    contact_purged = BooleanField(default=False)


class LoginAttempt(BaseModel):
    username = CharField(index=True)
    ip_addr = CharField(null=True)
    success = BooleanField(default=False)
    created_at = DateTimeField(default=datetime.datetime.now, index=True)


class AuditLog(BaseModel):
    actor = ForeignKeyField(User, null=True, on_delete="SET NULL")
    action = CharField(index=True)
    target_type = CharField(null=True)
    target_id = CharField(null=True)
    summary = TextField(null=True)
    ip_addr = CharField(null=True)
    user_agent = TextField(null=True)
    created_at = DateTimeField(default=datetime.datetime.now, index=True)


ALL_MODELS = [User, Category, Location, AppConfig, LostItem, ItemPhoto, ItemStatusLog,
              ItemMovementLog, Inquiry, LoginAttempt, AuditLog]


def make_database(path, journal_mode="delete"):
    return SqliteDatabase(path, pragmas={
        "foreign_keys": 1,
        "journal_mode": journal_mode,
        "busy_timeout": 5000,
    })


def migrate_schema(database):
    """テーブル作成と、不足列の自動追加。user_version が古いときだけ実行するのでCGIでも軽い。"""
    current = database.execute_sql("PRAGMA user_version").fetchone()[0]
    if current >= SCHEMA_VERSION and database.table_exists("appconfig"):
        return False
    with database.atomic():
        from playhouse.migrate import SqliteMigrator, migrate
        new_models = [m for m in ALL_MODELS if not database.table_exists(m._meta.table_name)]
        database.create_tables(new_models, safe=True)
        migrator = SqliteMigrator(database)
        ops = []
        for model in ALL_MODELS:
            table = model._meta.table_name
            if model in new_models:
                continue
            existing = {c.name for c in database.get_columns(table)}
            for field in model._meta.sorted_fields:
                if field.column_name not in existing:
                    if not field.null and field.default is None:
                        field.null = True  # 既存行があるので NULL 許容で追加
                    ops.append(migrator.add_column(table, field.column_name, field))
        if ops:
            migrate(*ops)
        if not AppConfig.select().exists():
            AppConfig.create()
    database.execute_sql("PRAGMA user_version = %d" % SCHEMA_VERSION)
    return True
