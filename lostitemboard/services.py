# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""業務ロジック（画面から独立させてテストしやすくする）"""
import csv
import datetime
import io
import os
import re
import tempfile
import uuid

from peewee import IntegrityError, fn

from . import constants as C
from .models import (
    AppConfig, AuditLog, Category, Inquiry, ItemMovementLog, ItemPhoto, ItemStatusLog,
    Location, LostItem, db,
)
from .settings import settings

try:  # Pillow は任意（無ければリサイズせず保存）
    from PIL import Image, ImageOps
except Exception:  # pragma: no cover
    Image = None


class ValidationError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(errors))
        self.errors = errors


def now():
    return datetime.datetime.now().replace(microsecond=0)


def today():
    return datetime.date.today()


def get_config():
    cfg = AppConfig.select().order_by(AppConfig.id).first()
    if cfg is None:
        cfg = AppConfig.create()
    return cfg


def log_audit(user, action, target_type=None, target_id=None, summary=None, req=None):
    ip_addr = user_agent = None
    if req is not None:
        try:
            ip_addr = req.remote_addr
            user_agent = (req.environ.get("HTTP_USER_AGENT") or "")[:300]
        except Exception:
            pass
    AuditLog.create(
        actor=user if (user is not None and getattr(user, "id", None)) else None,
        action=action, target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        summary=summary, ip_addr=ip_addr, user_agent=user_agent,
    )


# ---- parsing helpers ---------------------------------------------------
def parse_date(value, field_label, errors, required=False):
    value = (value or "").strip()
    if not value:
        if required:
            errors.append("%sを入力してください。" % field_label)
        return None
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        errors.append("%sの形式が正しくありません。" % field_label)
        return None


def parse_int(value, field_label, errors, minimum=None, maximum=None, required=False):
    value = (value or "").strip().replace(",", "")
    if value == "":
        if required:
            errors.append("%sを入力してください。" % field_label)
        return None
    try:
        num = int(value)
    except ValueError:
        errors.append("%sは数値で入力してください。" % field_label)
        return None
    if minimum is not None and num < minimum:
        errors.append("%sは%d以上にしてください。" % (field_label, minimum))
        return None
    if maximum is not None and num > maximum:
        errors.append("%sは%d以下にしてください。" % (field_label, maximum))
        return None
    return num


def clean(value, max_len=None):
    value = (value or "").strip()
    if max_len:
        value = value[:max_len]
    return value or None


def truthy(value):
    return str(value or "").lower() in ("1", "on", "true", "yes")


# ---- deadlines ---------------------------------------------------------
def item_deadlines(item, config):
    """保管期限と警察提出期限を計算する。"""
    res = {"police_deadline": None, "police_left": None, "retention_until": None,
           "retention_left": None, "level": None, "reason": None}
    if item.status not in C.OPEN_STATUSES or not item.found_on:
        return res
    found_on = item.found_on
    if isinstance(found_on, str):
        found_on = datetime.date.fromisoformat(found_on)
    t = today()
    cat = item.category
    if config.police_deadline_enabled and cat.police_required and item.status != "disposal_pending":
        res["police_deadline"] = found_on + datetime.timedelta(days=config.police_deadline_days)
        res["police_left"] = (res["police_deadline"] - t).days
    days = cat.retention_days if cat.retention_days is not None else config.default_retention_days
    res["retention_until"] = found_on + datetime.timedelta(days=days)
    res["retention_left"] = (res["retention_until"] - t).days

    # 優先度: 警察提出期限 → 保管期限
    candidates = []
    if res["police_left"] is not None and item.status != "police_submitted":
        candidates.append((res["police_left"], "警察提出", min(3, config.alert_before_days)))
    candidates.append((res["retention_left"], "保管期限", config.alert_before_days))
    for left, reason, warn in sorted(candidates, key=lambda c: c[0]):
        if left < 0:
            res["level"], res["reason"] = "overdue", reason
            break
        if left <= warn:
            res["level"], res["reason"] = "soon", reason
            break
    return res


def attach_deadlines(items, config):
    out = []
    for item in items:
        item.dl = item_deadlines(item, config)
        out.append(item)
    return out


# ---- control number ----------------------------------------------------
def next_control_no(found_on, config):
    prefix = "%s%s-" % (config.control_no_prefix or "", found_on.strftime("%y"))
    # 文字列順だと 9999 の次（10000）を正しく扱えないため、桁数 → 文字列の順で並べる
    last = (LostItem.select(LostItem.control_no)
            .where(fn.SUBSTR(LostItem.control_no, 1, len(prefix)) == prefix)
            .order_by(fn.LENGTH(LostItem.control_no).desc(), LostItem.control_no.desc()).first())
    seq = 1
    if last and last.control_no:
        m = re.search(r"(\d+)$", last.control_no)
        if m:
            seq = int(m.group(1)) + 1
    return "%s%04d" % (prefix, seq)


# ---- items ---------------------------------------------------------------
def _fill_item(item, data, config, errors):
    item.found_on = parse_date(data.get("found_on"), "発見日", errors, required=True)
    if item.found_on and item.found_on > today():
        errors.append("発見日に未来の日付は指定できません。")
    ft = clean(data.get("found_time"), 5)
    if ft and not re.match(r"^\d{1,2}:\d{2}$", ft):
        errors.append("発見時刻の形式が正しくありません。")
        ft = None
    item.found_time = ft
    item.title = clean(data.get("title"), 100)
    if not item.title:
        errors.append("品名を入力してください。")
    item.description = clean(data.get("description"), 2000)
    item.found_location_detail = clean(data.get("found_location_detail"), 100)
    item.cash_amount = parse_int(data.get("cash_amount"), "現金の金額", errors, minimum=0, maximum=100_000_000)
    item.finder_type = data.get("finder_type") if data.get("finder_type") in C.FINDER_TYPES else "staff"
    item.finder_rights = data.get("finder_rights") if data.get("finder_rights") in C.FINDER_RIGHTS else "unknown"
    item.public_title = clean(data.get("public_title"), 60)
    item.note_internal = clean(data.get("note_internal"), 2000)
    if config.enable_contact_memo:
        item.contact_memo = clean(data.get("contact_memo"), 1000)

    cat = Category.get_or_none(Category.id == parse_int(data.get("category"), "カテゴリ", errors))
    if cat is None:
        errors.append("カテゴリを選択してください。")
    else:
        item.category = cat
    loc = Location.get_or_none(Location.id == parse_int(data.get("found_location"), "発見場所", errors))
    if loc is None:
        errors.append("発見場所を選択してください。")
    else:
        item.found_location = loc
    st = Location.get_or_none(Location.id == parse_int(data.get("storage_location"), "保管場所", errors))
    if st is None:
        errors.append("保管場所を選択してください。")
    return st


def _public_flag(data, category):
    val = data.get("is_public")
    if val in (None, "", "auto"):
        return bool(category.is_public)
    return truthy(val)


def create_item(data, user, config, req=None):
    errors = []
    item = LostItem()
    storage = _fill_item(item, data, config, errors)
    if errors:
        raise ValidationError(errors)
    item.storage_location = storage
    item.is_valuable = truthy(data.get("is_valuable")) or item.category.is_valuable or bool(item.cash_amount)
    item.is_public = _public_flag(data, item.category)
    item.created_by = item.updated_by = user
    item.created_at = item.updated_at = now()
    for attempt in range(5):  # 同時登録で管理番号が重複した場合は採番し直す
        try:
            with db.atomic():
                item.control_no = next_control_no(item.found_on, config)
                item.save(force_insert=True)
                ItemMovementLog.create(item=item, from_location=None, to_location=storage, moved_by=user, note="新規登録")
                log_audit(user, "create_item", "LostItem", item.id, "%s %s" % (item.control_no, item.title), req)
            return item
        except IntegrityError:
            item.id = None
            if attempt == 4:
                raise
    return item


def update_item(item, data, user, config, req=None):
    errors = []
    old_storage = item.storage_location
    storage = _fill_item(item, data, config, errors)
    if errors:
        raise ValidationError(errors)
    item.is_valuable = truthy(data.get("is_valuable")) or bool(item.cash_amount)
    item.is_public = _public_flag(data, item.category)
    item.updated_by = user
    item.updated_at = now()
    with db.atomic():
        item.storage_location = storage
        item.save()
        if old_storage.id != storage.id:
            ItemMovementLog.create(item=item, from_location=old_storage, to_location=storage,
                                   moved_by=user, note=clean(data.get("move_note"), 200) or "編集画面から変更")
            log_audit(user, "move_storage", "LostItem", item.id, "%s → %s" % (old_storage.name, storage.name), req)
        log_audit(user, "update_item", "LostItem", item.id, "%s %s" % (item.control_no, item.title), req)
    return item


def move_items(items, to_location, user, note=None, req=None):
    with db.atomic():
        for item in items:
            if item.storage_location_id == to_location.id:
                continue
            old = item.storage_location
            item.storage_location = to_location
            item.updated_by, item.updated_at = user, now()
            item.save()
            ItemMovementLog.create(item=item, from_location=old, to_location=to_location, moved_by=user, note=note)
            log_audit(user, "move_storage", "LostItem", item.id, "%s → %s" % (old.name, to_location.name), req)


def delete_item(item, user, req=None):
    summary = "%s %s" % (item.control_no, item.title)
    item_id = item.id
    with db.atomic():
        for photo in list(item.photos):
            _remove_photo_file(photo)
        item.delete_instance(recursive=True)
        log_audit(user, "delete_item", "LostItem", item_id, summary, req)


def allowed_transitions(item, user, config):
    """現在の状態とユーザー権限から、選べる操作の一覧を返す。"""
    s = item.status
    ap = user.is_approver
    acts = []
    if s == "stored":
        acts.append(("returned", "返却する", "success"))
        if config.enable_approval_for_police and not ap:
            acts.append(("police_pending", "警察提出を申請", "outline-primary"))
        else:
            acts.append(("police_submitted", "警察へ提出済にする", "outline-primary"))
        if config.enable_approval_for_disposal and not ap:
            acts.append(("disposal_pending", "廃棄を申請", "outline-danger"))
        else:
            acts.append(("disposed", "廃棄済にする", "outline-danger"))
    elif s == "police_pending":
        if ap:
            acts.append(("police_submitted", "承認して提出済にする", "primary"))
        acts.append(("returned", "返却する（持ち主判明）", "success"))
        acts.append(("stored", "申請を取り消す", "outline-secondary"))
    elif s == "disposal_pending":
        if ap:
            acts.append(("disposed", "承認して廃棄済にする", "danger"))
        acts.append(("returned", "返却する（持ち主判明）", "success"))
        acts.append(("stored", "申請を取り消す", "outline-secondary"))
    else:
        if ap:
            acts.append(("stored", "保管中に戻す（取消）", "outline-secondary"))
    return acts


def change_status(item, new_status, user, config, note=None, req=None, extra=None):
    """状態遷移。返却は return_item を使う。"""
    if new_status not in C.STATUS:
        raise ValidationError(["不正な状態です。"])
    allowed = [a[0] for a in allowed_transitions(item, user, config)]
    if new_status not in allowed:
        raise ValidationError(["この操作を行う権限がないか、現在の状態からは変更できません。"])
    if new_status == "returned":
        raise ValidationError(["返却は返却画面から登録してください。"])
    extra = extra or {}
    old = item.status
    t = now()
    if new_status in C.PENDING_STATUSES:
        item.requested_at, item.requested_by = t, user
    elif new_status == "police_submitted":
        item.police_submitted_at = t
        item.police_receipt_no = clean(extra.get("police_receipt_no"), 50) or item.police_receipt_no
        item.closed_at = t
    elif new_status == "disposed":
        item.disposed_at = t
        item.closed_at = t
    elif new_status == "stored":
        item.closed_at = None
        item.requested_at = item.requested_by = None
    item.status = new_status
    item.updated_by, item.updated_at = user, t
    with db.atomic():
        item.save()
        ItemStatusLog.create(item=item, from_status=old, to_status=new_status, changed_by=user, note=clean(note, 500))
        log_audit(user, "change_status", "LostItem", item.id,
                  "%s: %s → %s" % (item.control_no, C.STATUS[old]["label"], C.STATUS[new_status]["label"]), req)


def return_item(item, user, data, req=None):
    errors = []
    if item.status not in C.OPEN_STATUSES:
        errors.append("この物品は既に処理済みです。")
    method = clean(data.get("return_verification"), 50)
    if not method:
        errors.append("本人確認の方法を選択してください。")
    d = parse_date(data.get("returned_on"), "返却日", errors) or today()
    tm = clean(data.get("returned_time"), 5) or now().strftime("%H:%M")
    try:
        returned_at = datetime.datetime.combine(d, datetime.datetime.strptime(tm, "%H:%M").time())
    except ValueError:
        errors.append("返却時刻の形式が正しくありません。")
        returned_at = now()
    if errors:
        raise ValidationError(errors)
    old = item.status
    item.status = "returned"
    item.returned_at = returned_at
    item.returned_by = user
    item.return_verification = method
    item.return_note = clean(data.get("return_note"), 500)
    item.closed_at = now()
    item.updated_by, item.updated_at = user, now()
    with db.atomic():
        item.save()
        ItemStatusLog.create(item=item, from_status=old, to_status="returned", changed_by=user,
                             note="本人確認: %s%s" % (method, (" / " + item.return_note) if item.return_note else ""))
        # 関連する問い合わせを「該当あり」に
        for inq in item.inquiries:
            if inq.status not in ("closed",):
                inq.status, inq.closed_at, inq.updated_at = "closed", now(), now()
                inq.save()
        log_audit(user, "return_item", "LostItem", item.id, "%s 返却（%s）" % (item.control_no, method), req)


# ---- photos ------------------------------------------------------------------
ALLOWED_EXT = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
               ".heic": "image/heic", ".gif": "image/gif"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024


def save_photo(item, upload, user, config, req=None):
    if settings.demo_mode:
        raise ValidationError(["デモ環境では写真をアップロードできません。"])
    if not config.enable_photos:
        raise ValidationError(["写真機能は無効になっています。"])
    if item.photos.count() >= config.max_photos_per_item:
        raise ValidationError(["写真は1件につき%d枚までです。" % config.max_photos_per_item])
    name = getattr(upload, "raw_filename", None) or upload.filename or "photo.jpg"
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXT:
        raise ValidationError(["画像ファイル（JPEG / PNG / WebP / GIF）を選択してください。"])

    rel_dir = os.path.join("items", str(item.id))
    abs_dir = os.path.join(settings.upload_dir, rel_dir)
    os.makedirs(abs_dir, exist_ok=True)
    tmp_path = os.path.join(abs_dir, ".upload-%s" % uuid.uuid4().hex)
    size = 0
    with open(tmp_path, "wb") as out:
        src = upload.file
        src.seek(0)
        while True:
            chunk = src.read(65536)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                out.close()
                os.remove(tmp_path)
                raise ValidationError(["ファイルサイズが大きすぎます（15MBまで）。"])
            out.write(chunk)

    def _reject(msg):
        for p in (tmp_path, tmp_path + ".jpg"):
            if os.path.exists(p):
                os.remove(p)
        raise ValidationError([msg])

    # 拡張子だけでなく中身も画像か確認する（画像に見せかけた別形式のファイルを保存しない）
    sniffed = sniff_image(tmp_path)
    if sniffed is None:
        _reject("画像ファイルとして読み取れませんでした（JPEG / PNG / WebP / GIF）。")
    final_ext = sniffed
    ctype = ALLOWED_EXT[sniffed]
    if Image is not None:
        try:
            with Image.open(tmp_path) as im:
                im = ImageOps.exif_transpose(im)  # 向きを補正しつつ EXIF（位置情報など）を除去
                im.thumbnail((config.photo_max_px, config.photo_max_px))
                if im.mode not in ("RGB", "L"):
                    im = im.convert("RGB")
                out_path = tmp_path + ".jpg"
                im.save(out_path, "JPEG", quality=85, optimize=True)
            os.replace(out_path, tmp_path)
            final_ext, ctype = ".jpg", "image/jpeg"
        except Exception:
            if sniffed == ".heic":
                _reject("この画像形式はサーバーで変換できません。JPEGで撮影してください。")
            _reject("画像を読み取れませんでした。ファイルが壊れていないか確認してください。")
    file_name = "%s%s" % (uuid.uuid4().hex, final_ext)
    os.replace(tmp_path, os.path.join(abs_dir, file_name))
    photo = ItemPhoto.create(item=item, file_name="%s/%s" % (rel_dir.replace(os.sep, "/"), file_name),
                             original_name=name[:200], content_type=ctype,
                             size_bytes=os.path.getsize(os.path.join(abs_dir, file_name)))
    log_audit(user, "add_photo", "LostItem", item.id, "%s 写真追加" % item.control_no, req)
    return photo


def sniff_image(path):
    """ファイル先頭のマジックナンバーから画像形式（拡張子）を判定する。画像でなければ None。"""
    with open(path, "rb") as f:
        head = f.read(16)
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1"):
        return ".heic"
    return None


def photo_path(photo):
    root = os.path.normpath(settings.upload_dir)
    path = os.path.normpath(os.path.join(root, photo.file_name))
    if not path.startswith(root + os.sep):
        return None
    return path


def _remove_photo_file(photo):
    path = photo_path(photo)
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def delete_photo(photo, user, req=None):
    item = photo.item
    _remove_photo_file(photo)
    photo.delete_instance()
    log_audit(user, "delete_photo", "LostItem", item.id, "%s 写真削除" % item.control_no, req)


# ---- search ------------------------------------------------------------------
def items_query():
    FoundLoc = Location.alias()
    return (LostItem.select(LostItem, Category, FoundLoc)
            .join(Category, on=(LostItem.category == Category.id))
            .switch(LostItem)
            .join(FoundLoc, on=(LostItem.found_location == FoundLoc.id), attr="found_location"))


def search_items(params, config):
    """一覧・CSV共通の検索。params は文字列の dict。"""
    q = items_query()
    view = params.get("view") or "open"
    status = params.get("status")
    if status in C.STATUS:
        q = q.where(LostItem.status == status)
    elif view == "open":
        q = q.where(LostItem.status.in_(C.OPEN_STATUSES))
    elif view == "closed":
        q = q.where(LostItem.status.in_(C.CLOSED_STATUSES))
    errors = []
    d1 = parse_date(params.get("date_from"), "開始日", errors)
    d2 = parse_date(params.get("date_to"), "終了日", errors)
    if d1:
        q = q.where(LostItem.found_on >= d1)
    if d2:
        q = q.where(LostItem.found_on <= d2)
    for key, field in (("category", LostItem.category), ("found_location", LostItem.found_location),
                       ("storage_location", LostItem.storage_location)):
        val = params.get(key)
        if val and val.isdecimal():
            q = q.where(field == int(val))
    if params.get("valuable"):
        q = q.where(LostItem.is_valuable == True)  # noqa: E712
    kw = (params.get("q") or "").strip()
    for word in kw.split()[:5]:
        like = "%%%s%%" % word
        q = q.where(LostItem.title ** like | LostItem.description ** like | LostItem.control_no ** like
                    | LostItem.found_location_detail ** like | LostItem.note_internal ** like)
    sort = params.get("sort") or "new"
    if sort == "old":
        q = q.order_by(LostItem.found_on.asc(), LostItem.id.asc())
    elif sort == "deadline":
        q = q.order_by(LostItem.found_on.asc(), LostItem.id.asc())
    else:
        q = q.order_by(LostItem.found_on.desc(), LostItem.id.desc())
    alert = params.get("alert")
    if alert in ("overdue", "soon", "any"):
        items = attach_deadlines(q, config)
        keep = {"overdue": ("overdue",), "soon": ("soon",), "any": ("overdue", "soon")}[alert]
        return [i for i in items if i.dl["level"] in keep]
    return q


# ---- dashboard / stats ----------------------------------------------------------
def dashboard(config):
    open_items = attach_deadlines(items_query().where(LostItem.status.in_(C.OPEN_STATUSES))
                                  .order_by(LostItem.found_on.asc()), config)
    police_due = [i for i in open_items if i.dl["police_left"] is not None and i.status == "stored"
                  and i.dl["police_left"] <= 3]
    retention_due = [i for i in open_items if i.dl["retention_left"] is not None and i.dl["retention_left"] < 0
                     and i not in police_due]
    pending = [i for i in open_items if i.status in C.PENDING_STATUSES]
    t = today()
    month_start = t.replace(day=1)
    return {
        "open_count": len(open_items),
        "valuable_count": sum(1 for i in open_items if i.is_valuable),
        "police_due": police_due,
        "retention_due": retention_due,
        "pending": pending,
        "new_inquiries": list(Inquiry.select().where(Inquiry.status == "new").order_by(Inquiry.created_at.desc()).limit(10)),
        "inquiry_open_count": Inquiry.select().where(Inquiry.status.in_(["new", "searching"])).count(),
        "today_count": LostItem.select().where(LostItem.found_on == t).count(),
        "month_count": LostItem.select().where(LostItem.found_on >= month_start).count(),
        "month_returned": LostItem.select().where((LostItem.status == "returned") & (LostItem.returned_at >= datetime.datetime.combine(month_start, datetime.time()))).count(),
        "recent": list(items_query().order_by(LostItem.created_at.desc()).limit(8)),
    }


def _month_add(d, n):
    y, m = d.year + (d.month - 1 + n) // 12, (d.month - 1 + n) % 12 + 1
    return datetime.date(y, m, 1)


def stats(months=12):
    t = today()
    start = _month_add(t.replace(day=1), -(months - 1))
    rows = []
    for i in range(months):
        m0 = _month_add(start, i)
        m1 = _month_add(start, i + 1)
        base = LostItem.select().where((LostItem.found_on >= m0) & (LostItem.found_on < m1))
        total = base.count()
        by_status = {s: 0 for s in C.STATUS}
        for r in base.select(LostItem.status, fn.COUNT(LostItem.id).alias("n")).group_by(LostItem.status).dicts():
            by_status[r["status"]] = r["n"]
        rows.append({"month": m0, "total": total, "by_status": by_status})
    period = LostItem.select().where(LostItem.found_on >= start)
    total = period.count()
    returned = period.where(LostItem.status == "returned").count()
    closed = period.where(LostItem.status.in_(C.CLOSED_STATUSES)).count()
    by_cat = list(period.select(Category.name, fn.COUNT(LostItem.id).alias("n"),
                                fn.SUM(LostItem.status == "returned").alias("ret"))
                  .join(Category).group_by(Category.id).order_by(fn.COUNT(LostItem.id).desc()).dicts())
    by_loc = list(period.select(Location.name, fn.COUNT(LostItem.id).alias("n"))
                  .join(Location, on=(LostItem.found_location == Location.id))
                  .group_by(Location.id).order_by(fn.COUNT(LostItem.id).desc()).limit(10).dicts())
    # 返却までの日数
    ret_items = period.where((LostItem.status == "returned") & LostItem.returned_at.is_null(False))
    days = [(i.returned_at.date() - i.found_on).days for i in ret_items]
    return {
        "rows": rows, "max_month": max([r["total"] for r in rows] + [1]), "start": start,
        "total": total, "returned": returned, "closed": closed,
        "return_rate": (returned * 100.0 / closed) if closed else None,
        "avg_days_to_return": (sum(days) / len(days)) if days else None,
        "by_cat": by_cat, "by_loc": by_loc, "max_cat": max([c["n"] for c in by_cat] + [1]),
        "max_loc": max([c["n"] for c in by_loc] + [1]),
    }


# ---- inquiries ---------------------------------------------------------------------
def create_inquiry(data, channel, user=None, req=None):
    errors = []
    inq = Inquiry(channel=channel if channel in C.INQUIRY_CHANNELS else "other")
    inq.lost_on = parse_date(data.get("lost_on"), "なくした日", errors)
    if inq.lost_on and inq.lost_on > today():
        errors.append("なくした日に未来の日付は指定できません。")
    inq.lost_place = clean(data.get("lost_place"), 100)
    cid = data.get("category")
    inq.category = Category.get_or_none(Category.id == int(cid)) if (cid or "").isdecimal() else None
    inq.description = clean(data.get("description"), 1000)
    if not inq.description:
        errors.append("なくした物の特徴を入力してください。")
    inq.contact = clean(data.get("contact"), 300)
    if channel == "web" and not inq.contact:
        errors.append("ご連絡先を入力してください。")
    inq.staff_note = clean(data.get("staff_note"), 1000)
    if errors:
        raise ValidationError(errors)
    inq.handled_by = user
    inq.ip_addr = req.remote_addr if req is not None else None
    inq.created_at = inq.updated_at = now()
    inq.save()
    log_audit(user, "create_inquiry", "Inquiry", inq.id, "%s受付" % C.INQUIRY_CHANNELS[inq.channel], req)
    return inq


def update_inquiry(inq, data, user, req=None):
    status = data.get("status")
    if status in C.INQUIRY_STATUS:
        inq.status = status
        inq.closed_at = now() if status == "closed" else None
    if "staff_note" in data:
        inq.staff_note = clean(data.get("staff_note"), 1000)
    mid = data.get("matched_item")
    if mid is not None:
        before = inq.matched_item_id
        inq.matched_item = LostItem.get_or_none(LostItem.id == int(mid)) if mid.isdecimal() else None
        if inq.matched_item and inq.matched_item.id != before and status is None:
            inq.status = "found"
    inq.handled_by = user
    inq.updated_at = now()
    inq.save()
    log_audit(user, "update_inquiry", "Inquiry", inq.id, C.INQUIRY_STATUS[inq.status]["label"], req)


def _bigrams(text):
    text = re.sub(r"[\s、。・,.\-()（）「」/]+", "", (text or "").lower())
    return {text[i:i + 2] for i in range(len(text) - 1)}


# 一致判定で無視するありふれた2文字
STOP_BIGRAMS = {"です", "ます", "した", "して", "てい", "いる", "ある", "あり", "った", "いた", "ので", "から",
                "ない", "もの", "これ", "それ", "入っ", "って", "ての", "その", "この", "など", "くら", "らい"}


def match_score(inq, item):
    score = 0
    reasons = []
    if inq.category_id and inq.category_id == item.category_id:
        score += 3
        reasons.append("カテゴリ一致")
    elif inq.category_id:
        score -= 2  # カテゴリが明らかに違う
    if inq.lost_on and item.found_on:
        diff = (item.found_on - inq.lost_on).days
        if -1 <= diff <= 14:
            score += 2 if diff <= 3 else 1
            reasons.append("日付が近い")
    common = (_bigrams(inq.description) & _bigrams("%s %s" % (item.title, item.description or ""))) - STOP_BIGRAMS
    if len(common) >= 2:
        score += min(len(common), 6)
        reasons.append("特徴の一致 %d" % len(common))
    if inq.lost_place and _bigrams(inq.lost_place) & _bigrams(
            "%s %s" % (item.found_location.name, item.found_location_detail or "")):
        score += 1
        reasons.append("場所が近い")
    return score, reasons


def match_items_for_inquiry(inq, limit=8):
    q = items_query().where(LostItem.status.in_(C.OPEN_STATUSES))
    if inq.lost_on:
        q = q.where(LostItem.found_on >= inq.lost_on - datetime.timedelta(days=1))
    out = []
    for item in q:
        score, reasons = match_score(inq, item)
        if score >= 4:
            out.append((score, item, reasons))
    out.sort(key=lambda x: (-x[0], -x[1].id))
    return out[:limit]


def match_inquiries_for_item(item, limit=5):
    out = []
    for inq in Inquiry.select().where(Inquiry.status.in_(["new", "searching"])):
        score, reasons = match_score(inq, item)
        if score >= 4:
            out.append((score, inq, reasons))
    out.sort(key=lambda x: -x[0])
    return out[:limit]


# ---- public page -----------------------------------------------------------------------
def public_items(config, params):
    since = today() - datetime.timedelta(days=config.public_days)
    q = (items_query().where((LostItem.status.in_(C.OPEN_STATUSES)) & (LostItem.is_public == True)  # noqa: E712
                             & (Category.is_public == True) & (LostItem.found_on >= since))  # noqa: E712
         .order_by(LostItem.found_on.desc(), LostItem.id.desc()))
    cid = params.get("category")
    if cid and cid.isdecimal():
        q = q.where(LostItem.category == int(cid))
    d = params.get("date")
    errors = []
    dd = parse_date(d, "日付", errors)
    if dd:
        q = q.where((LostItem.found_on >= dd - datetime.timedelta(days=1)))
    return q


def public_label(item):
    """公開ページでの表示名。貴重品は品名を伏せる。"""
    if item.public_title:
        return item.public_title
    if item.is_valuable or item.category.is_valuable:
        return "%s（詳細は窓口で確認）" % item.category.name
    return item.title


# ---- csv -----------------------------------------------------------------------------------
_CSV_FORMULA_CHARS = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value):
    """Excel などで開いたときに数式として実行されないよう、先頭が = + - @ の文字列は ' を付ける"""
    if isinstance(value, str) and value.startswith(_CSV_FORMULA_CHARS):
        return "'" + value
    return value


class _SafeWriter:
    def __init__(self, out):
        self._w = csv.writer(out)

    def writerow(self, row):
        self._w.writerow([csv_safe(v) for v in row])


def export_items_csv(items, config, include_contact=False):
    out = io.StringIO()
    out.write("﻿")
    w = _SafeWriter(out)
    header = ["管理番号", "発見日", "発見時刻", "発見場所", "場所詳細", "カテゴリ", "品名", "特徴", "現金(円)",
              "貴重品", "拾得者", "拾得者の権利", "保管場所", "状態", "警察提出期限", "保管期限",
              "返却日時", "本人確認", "警察提出日時", "警察受理番号", "廃棄日時", "対応メモ", "登録者", "登録日時", "更新日時"]
    if include_contact:
        header.append("連絡先メモ")
    w.writerow(header)
    for item in items:
        dl = item_deadlines(item, config)
        row = [
            item.control_no, item.found_on, item.found_time or "", item.found_location.name,
            item.found_location_detail or "", item.category.name, item.title, item.description or "",
            item.cash_amount if item.cash_amount is not None else "", "○" if item.is_valuable else "",
            C.FINDER_TYPES.get(item.finder_type, ""), C.FINDER_RIGHTS.get(item.finder_rights, ""),
            item.storage_location.name, C.STATUS[item.status]["label"],
            dl["police_deadline"] or "", dl["retention_until"] or "",
            item.returned_at or "", item.return_verification or "", item.police_submitted_at or "",
            item.police_receipt_no or "", item.disposed_at or "", item.note_internal or "",
            item.created_by.name if item.created_by else "", item.created_at, item.updated_at,
        ]
        if include_contact:
            row.append(item.contact_memo or "")
        w.writerow(row)
    return out.getvalue()


def export_audit_csv(logs):
    out = io.StringIO()
    out.write("﻿")
    w = _SafeWriter(out)
    w.writerow(["日時", "実行者", "操作", "対象種別", "対象ID", "概要", "IPアドレス"])
    for log in logs:
        w.writerow([log.created_at, log.actor.name if log.actor else "-", C.AUDIT_ACTIONS.get(log.action, log.action),
                    log.target_type or "", log.target_id or "", log.summary or "", log.ip_addr or ""])
    return out.getvalue()


# ---- QR ----------------------------------------------------------------------------------------
def qr_svg(data):
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue()


# ---- maintenance ------------------------------------------------------------------------------
def purge_expired(config, force=False):
    """個人情報・写真の保持期限切れを削除する。1日1回、管理者がアクセスした時などに実行。"""
    t = now()
    if not force and config.last_purge_at and (t - config.last_purge_at).total_seconds() < 86400:
        return None
    result = {"inquiries": 0, "photos": 0, "contact_memos": 0}
    if config.inquiry_contact_retention_days > 0:
        limit = t - datetime.timedelta(days=config.inquiry_contact_retention_days)
        q = Inquiry.select().where((Inquiry.status == "closed") & (Inquiry.closed_at < limit)
                                   & (Inquiry.contact_purged == False))  # noqa: E712
        for inq in q:
            inq.contact = None
            inq.ip_addr = None
            inq.contact_purged = True
            inq.save()
            result["inquiries"] += 1
        # 処理済み物品の「持ち主の連絡先メモ」も同じ日数で消去する
        result["contact_memos"] = (LostItem.update(contact_memo=None)
                                   .where(LostItem.status.in_(C.CLOSED_STATUSES) & (LostItem.closed_at < limit)
                                          & LostItem.contact_memo.is_null(False))
                                   .execute())
    if config.purge_closed_after_days > 0:
        limit = t - datetime.timedelta(days=config.purge_closed_after_days)
        photos = (ItemPhoto.select().join(LostItem)
                  .where(LostItem.status.in_(C.CLOSED_STATUSES) & (LostItem.closed_at < limit)))
        for p in photos:
            _remove_photo_file(p)
            p.delete_instance()
            result["photos"] += 1
    config.last_purge_at = t
    config.save()
    if result["inquiries"] or result["photos"] or result["contact_memos"]:
        log_audit(None, "purge", None, None, "問い合わせ連絡先 %d件 / 物品の連絡先メモ %d件 / 写真 %d枚 を削除"
                  % (result["inquiries"], result["contact_memos"], result["photos"]))
    return result


def backup_database():
    """SQLite のオンラインバックアップを一時ファイルに作り、そのパスを返す。"""
    import sqlite3
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    src = sqlite3.connect(settings.db_path)
    dst = sqlite3.connect(path)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    return path


def send_mail(subject, body):
    """通知メール（config.ini の [mail] が有効な場合のみ）。失敗しても処理は止めない。"""
    if not settings.mail_enabled or not settings.mail_to:
        return False
    import smtplib
    from email.mime.text import MIMEText
    from email.header import Header
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = settings.mail_from or settings.mail_user
    msg["To"] = settings.mail_to
    try:
        if settings.mail_tls == "ssl":
            smtp = smtplib.SMTP_SSL(settings.mail_host, settings.mail_port, timeout=10)
        else:
            smtp = smtplib.SMTP(settings.mail_host, settings.mail_port, timeout=10)
            if settings.mail_tls == "starttls":
                smtp.starttls()
        if settings.mail_user:
            smtp.login(settings.mail_user, settings.mail_password)
        smtp.sendmail(msg["From"], [a.strip() for a in settings.mail_to.split(",")], msg.as_string())
        smtp.quit()
        return True
    except Exception:
        return False


def apply_preset(preset_key):
    preset = C.PRESETS.get(preset_key) or C.PRESETS["generic"]
    with db.atomic():
        if not Category.select().exists():
            for i, (name, valuable, public) in enumerate(preset["categories"]):
                Category.create(name=name, is_valuable=bool(valuable), is_public=bool(public), sort_order=i * 10)
        if not Location.select().exists():
            for i, name in enumerate(preset["found"]):
                Location.create(name=name, is_found=True, is_storage=False, sort_order=i * 10)
            for i, name in enumerate(preset["storage"]):
                Location.create(name=name, is_found=False, is_storage=True, sort_order=100 + i * 10)

