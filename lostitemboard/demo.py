# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""デモ環境用のサンプルデータ投入と自動リセット。

config.ini の [demo] enabled = true のとき、リクエストのたびに最終リセット時刻を確認し、
reset_hours を過ぎていれば DB を作り直す。cron 不要なのでレンタルサーバーの CGI でも動く。
"""
import datetime
import os
import random
import time

from . import services
from .models import (
    Category, Inquiry, ItemMovementLog, ItemStatusLog, Location, LostItem, User, db, make_database,
    migrate_schema,
)
from .security import hash_password
from .settings import settings

DEMO_USERS = [
    # username, password, role, display name
    ("admin", "demo-admin", "admin", "管理者（デモ）"),
    ("approver", "demo-approver", "approver", "承認者 山田"),
    ("staff", "demo-staff", "staff", "受付 佐藤"),
]

SAMPLES = [
    # category, title, description, found_loc, valuable, cash
    ("現金・財布", "茶色の革製長財布", "二つ折り。中に現金とポイントカード数枚。", "会計・受付", True, 12340),
    ("現金・財布", "小銭入れ（赤）", "がま口タイプ。小銭のみ。", "売店・食堂", True, 860),
    ("カード・診察券類", "診察券入りカードケース", "透明ケースに診察券2枚。", "外来待合", True, None),
    ("スマートフォン・電子機器", "スマートフォン（黒）", "手帳型ケース。画面右上にひび。", "外来待合", True, None),
    ("スマートフォン・電子機器", "ワイヤレスイヤホン", "白い充電ケース入り。", "検査室前", True, None),
    ("鍵", "鍵束（3本）", "青いキーホルダー付き。自転車の鍵を含む。", "駐車場", True, None),
    ("眼鏡・補聴器・入れ歯", "老眼鏡", "べっ甲柄フレーム、黒いケース入り。", "外来待合", False, None),
    ("眼鏡・補聴器・入れ歯", "補聴器（右耳用）", "ベージュ。電池入り。", "病棟（デイルーム）", False, None),
    ("杖・歩行補助具", "折りたたみ杖", "紺色、花柄。", "正面玄関・風除室", False, None),
    ("衣類・帽子", "グレーのカーディガン", "女性用Mサイズ。", "病棟（デイルーム）", False, None),
    ("衣類・帽子", "ニット帽（黒）", "", "外来待合", False, None),
    ("傘", "ビニール傘", "65cm、取っ手に白いテープ。", "正面玄関・風除室", False, None),
    ("傘", "紺色の折りたたみ傘", "ストラップに名前の刺繍あり。", "トイレ", False, None),
    ("書類・お薬手帳", "お薬手帳", "ピンクの表紙。", "会計・受付", True, None),
    ("その他", "水筒（ステンレス 500ml）", "水色。", "売店・食堂", False, None),
    ("その他", "子ども用の靴（左のみ）", "16cm、赤。", "外来待合", False, None),
]


def _stamp_path():
    return os.path.join(settings.data_dir, "demo_reset.stamp")


def last_reset_time():
    try:
        return os.path.getmtime(_stamp_path())
    except OSError:
        return None


def next_reset_at():
    last = last_reset_time()
    if last is None:
        return None
    return datetime.datetime.fromtimestamp(last + settings.demo_reset_hours * 3600)


def reset_if_due():
    """デモの自動リセット。ロックファイルで同時実行を防ぐ。"""
    if not settings.demo_mode:
        return False
    last = last_reset_time()
    if last is not None and time.time() - last < settings.demo_reset_hours * 3600 and os.path.exists(settings.db_path):
        return False
    lock = os.path.join(settings.data_dir, "demo_reset.lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        # 古いロックは無視して進める（異常終了対策）
        if time.time() - os.path.getmtime(lock) > 120:
            os.remove(lock)
        return False
    try:
        rebuild()
    finally:
        os.close(fd)
        try:
            os.remove(lock)
        except OSError:
            pass
    return True


def rebuild():
    """DB とアップロードを消して、サンプルデータで作り直す。"""
    if db.obj is not None and not db.is_closed():
        db.close()
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            os.remove(settings.db_path + suffix)
        except OSError:
            pass
    database = make_database(settings.db_path, settings.sqlite_journal_mode)
    db.initialize(database)
    db.connect(reuse_if_open=True)
    migrate_schema(database)
    seed(preset="medical")
    with open(_stamp_path(), "w") as f:
        f.write(datetime.datetime.now().isoformat())


def seed(preset="medical", rnd=None):
    rnd = rnd or random.Random(20261010)
    services.apply_preset(preset)
    cfg = services.get_config()
    cfg.facility_name = "サンプル総合病院"
    cfg.public_enabled = True
    cfg.print_header_text = "サンプル総合病院 総務課"
    cfg.save()
    users = {}
    for username, pw, role, name in DEMO_USERS:
        users[role] = User.get_or_none(User.username == username) or User.create(
            username=username, password_hash=hash_password(pw), role=role, display_name=name)
    cats = {c.name: c for c in Category.select()}
    found_locs = {loc.name: loc for loc in Location.select().where(Location.is_found == True)}  # noqa: E712
    storages = list(Location.select().where(Location.is_storage == True))  # noqa: E712
    today = datetime.date.today()
    plan = [  # (days_ago, status)
        (0, "stored"), (0, "stored"), (1, "stored"), (2, "stored"), (3, "stored"), (5, "stored"),
        (6, "police_pending"), (8, "stored"), (9, "returned"), (12, "disposal_pending"), (15, "returned"),
        (20, "police_submitted"), (13, "stored"), (40, "returned"), (70, "disposed"), (95, "stored"),
    ]
    staff = users["staff"]
    for idx, (sample, (ago, status)) in enumerate(zip(SAMPLES, plan)):
        cat_name, title, desc, loc_name, valuable, cash = sample
        found_on = today - datetime.timedelta(days=ago)
        cat = cats.get(cat_name) or list(cats.values())[0]
        storage = storages[0] if valuable else rnd.choice(storages)
        created = datetime.datetime.combine(found_on, datetime.time(9 + idx % 8, (idx * 7) % 60))
        item = LostItem.create(
            control_no=services.next_control_no(found_on, cfg), found_on=found_on,
            found_time=created.strftime("%H:%M"),
            found_location=found_locs.get(loc_name) or list(found_locs.values())[0],
            category=cat, title=title, description=desc or None, cash_amount=cash, is_valuable=valuable,
            finder_type="visitor" if idx % 3 == 0 else "staff",
            finder_rights="waive" if idx % 3 == 0 else "unknown",
            storage_location=storage, status="stored", is_public=cat.is_public,
            created_by=staff, updated_by=staff, created_at=created, updated_at=created)
        ItemMovementLog.create(item=item, to_location=storage, moved_by=staff, note="新規登録", moved_at=created)
        if status != "stored":
            later = created + datetime.timedelta(days=min(ago, 2), hours=3)
            item.status = status
            if status == "returned":
                item.returned_at, item.returned_by, item.return_verification = later, staff, "運転免許証"
            elif status == "police_submitted":
                item.police_submitted_at, item.police_receipt_no = later, "R%s-%03d" % (today.strftime("%y"), idx)
            elif status == "disposed":
                item.disposed_at = later
            elif status in ("police_pending", "disposal_pending"):
                item.requested_at, item.requested_by = later, staff
            if status in ("returned", "police_submitted", "disposed"):
                item.closed_at = later
            item.updated_at = later
            item.save()
            ItemStatusLog.create(item=item, from_status="stored", to_status=status, changed_by=staff, changed_at=later)
    Inquiry.create(channel="web", lost_on=today - datetime.timedelta(days=1), lost_place="外来の待合",
                   category=cats.get("スマートフォン・電子機器"), description="黒いスマートフォン。手帳型のケースに入っています。",
                   contact="（デモのため架空）090-0000-0000", status="new")
    Inquiry.create(channel="phone", lost_on=today - datetime.timedelta(days=14), lost_place="1階のトイレ付近",
                   category=cats.get("傘"), description="紺色の折りたたみ傘。ストラップに刺繍があります。", contact="（デモのため架空）",
                   status="searching", handled_by=staff)
