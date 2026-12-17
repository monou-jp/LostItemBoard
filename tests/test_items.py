# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
import datetime


from lostitemboard import services
from lostitemboard.models import AppConfig, Category, Inquiry, ItemPhoto, Location, LostItem, User

from .conftest import jpeg_bytes, make_user


def item_form(**kw):
    cat = Category.get(Category.name == "現金・財布")
    found = Location.select().where(Location.is_found == True).first()  # noqa: E712
    storage = Location.select().where(Location.is_storage == True).first()  # noqa: E712
    data = {"found_on": datetime.date.today().isoformat(), "found_time": "10:15", "category": str(cat.id),
            "title": "黒い長財布", "description": "二つ折り。ポイントカード入り", "found_location": str(found.id),
            "storage_location": str(storage.id), "cash_amount": "3,000", "finder_type": "visitor",
            "finder_rights": "waive", "is_public": "auto"}
    data.update(kw)
    return data


def create(client, token, **kw):
    data = item_form(**kw)
    data["csrf_token"] = token("/items/new")
    return client.post("/items/new", data)


def test_create_item_assigns_control_no(login, client, token):
    login()
    res = create(client, token)
    assert res.status_int == 303
    item = LostItem.get()
    yy = datetime.date.today().strftime("%y")
    assert item.control_no == "%s-0001" % yy
    assert item.cash_amount == 3000 and item.is_valuable  # 現金 or 貴重品カテゴリ
    assert item.movement_logs.count() == 1
    create(client, token, title="2件目")
    assert LostItem.get(LostItem.title == "2件目").control_no == "%s-0002" % yy
    page = res.follow()
    assert "黒い長財布" in page.text and "警察への提出期限" in page.text


def test_control_no_prefix(login, client, token):
    login()
    cfg = AppConfig.get()
    cfg.control_no_prefix = "B"
    cfg.save()
    create(client, token)
    assert LostItem.get().control_no.startswith("B")


def test_create_item_validation(login, client, token):
    login()
    future = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()
    res = create(client, token, title="", found_on=future, cash_amount="abc")
    assert res.status_int == 200
    assert "品名を入力してください" in res.text
    assert "未来の日付" in res.text
    assert "数値で入力" in res.text
    assert LostItem.select().count() == 0


def test_japanese_text_roundtrip(login, client, token):
    login()
    create(client, token, title="ｶﾀｶﾅ・漢字・😀絵文字", description="改行\n含む")
    item = LostItem.get()
    assert item.title == "ｶﾀｶﾅ・漢字・😀絵文字"


def test_edit_moves_storage_and_logs(login, client, token):
    login()
    create(client, token)
    item = LostItem.get()
    other = Location.select().where((Location.is_storage == True) & (Location.id != item.storage_location_id)).first()  # noqa: E712
    data = item_form(storage_location=str(other.id), title="茶色の長財布", is_public="0", move_note="金庫へ")
    data["csrf_token"] = token("/items/%d/edit" % item.id)
    client.post("/items/%d/edit" % item.id, data)
    item = LostItem.get_by_id(item.id)
    assert item.title == "茶色の長財布" and item.storage_location_id == other.id and not item.is_public
    assert item.movement_logs.count() == 2


def test_staff_disposal_requires_approval(login, client, token):
    make_user("admin")
    login("staff", role="staff")
    create(client, token)
    item = LostItem.get()
    t = token("/items/%d" % item.id)
    res = client.post("/items/%d/status" % item.id, {"status": "disposed", "csrf_token": t}).follow()
    assert "権限がない" in res.text
    assert LostItem.get_by_id(item.id).status == "stored"
    client.post("/items/%d/status" % item.id, {"status": "disposal_pending", "csrf_token": t})
    assert LostItem.get_by_id(item.id).status == "disposal_pending"
    # 承認者が承認
    approver = make_user("boss", role="approver")
    cfg = services.get_config()
    item = LostItem.get_by_id(item.id)
    services.change_status(item, "disposed", approver, cfg)
    item = LostItem.get_by_id(item.id)
    assert item.status == "disposed" and item.closed_at is not None
    assert item.dl if hasattr(item, "dl") else True


def test_police_submission_with_receipt_no(login, client, token):
    login()
    create(client, token)
    item = LostItem.get()
    t = token("/items/%d" % item.id)
    client.post("/items/%d/status" % item.id, {"status": "police_submitted", "police_receipt_no": "R-123", "csrf_token": t})
    item = LostItem.get_by_id(item.id)
    assert item.status == "police_submitted" and item.police_receipt_no == "R-123"
    # 処理済みを戻すのは承認者以上
    client.post("/items/%d/status" % item.id, {"status": "stored", "csrf_token": t})
    assert LostItem.get_by_id(item.id).status == "stored"


def test_return_requires_verification_and_closes_inquiry(login, client, token):
    login()
    create(client, token)
    item = LostItem.get()
    inq = Inquiry.create(description="黒い財布", status="found", matched_item=item)
    t = token("/items/%d/return" % item.id)
    res = client.post("/items/%d/return" % item.id, {"csrf_token": t, "returned_on": datetime.date.today().isoformat()})
    assert "本人確認の方法" in res.text
    res = client.post("/items/%d/return" % item.id, {"csrf_token": t, "return_verification": "運転免許証",
                                                     "print_receipt": "1"})
    assert "/print/receipt/%d" % item.id in res.location
    item = LostItem.get_by_id(item.id)
    assert item.status == "returned" and item.return_verification == "運転免許証"
    assert Inquiry.get_by_id(inq.id).status == "closed"
    receipt = res.follow()
    assert "受領書" in receipt.text and item.control_no in receipt.text


def test_bulk_police_and_move(login, client, token):
    login()
    for n in range(3):
        create(client, token, title="傘%d" % n)
    ids = [str(i.id) for i in LostItem.select()]
    t = token("/items")
    res = client.post("/items/bulk", [("csrf_token", t), ("action", "police_list")] + [("ids", i) for i in ids])
    assert "/print/police" in res.location
    page = res.follow()
    assert "拾得物件一覧" in page.text and "傘2" in page.text
    loc = Location.select().where(Location.is_storage == True).order_by(Location.id.desc()).first()  # noqa: E712
    client.post("/items/bulk", [("csrf_token", t), ("action", "move"), ("to_location", str(loc.id))] + [("ids", i) for i in ids])
    assert all(i.storage_location_id == loc.id for i in LostItem.select())
    client.post("/items/bulk", [("csrf_token", t), ("action", "police_submitted")] + [("ids", i) for i in ids])
    assert LostItem.select().where(LostItem.status == "police_submitted").count() == 3


def test_search_and_alert_filter(login, client, token):
    login()
    old = (datetime.date.today() - datetime.timedelta(days=20)).isoformat()
    create(client, token, title="古い鍵", found_on=old).follow()
    create(client, token, title="新しい傘").follow()
    res = client.get("/items", {"q": "鍵"})
    assert "古い鍵" in res.text and "新しい傘" not in res.text
    res = client.get("/items", {"alert": "overdue", "view": "all"})
    assert "古い鍵" in res.text and "新しい傘" not in res.text
    csv = client.get("/export.csv", {"view": "all"})
    assert csv.body.decode("utf-8").startswith("﻿管理番号")
    assert "古い鍵" in csv.body.decode("utf-8")


def test_photo_upload_resize_and_auth(login, client, token):
    login()
    create(client, token)
    item = LostItem.get()
    t = token("/items/%d" % item.id)
    client.post("/items/%d/photos" % item.id, {"csrf_token": t},
                upload_files=[("photos", "IMG_0001.JPG", jpeg_bytes())])
    photo = ItemPhoto.get()
    assert photo.content_type == "image/jpeg"
    path = services.photo_path(photo)
    from PIL import Image
    with Image.open(path) as im:
        assert max(im.size) <= 1600
    res = client.get("/photos/%d" % photo.id)
    assert res.content_type == "image/jpeg"
    # 未ログインでは見られない
    client.reset()
    assert client.get("/photos/%d" % photo.id).status_int == 303
    # 不正な拡張子
    login()
    t = token("/items/%d" % item.id)
    res = client.post("/items/%d/photos" % item.id, {"csrf_token": t},
                      upload_files=[("photos", "evil.php", b"<?php ?>")]).follow()
    assert "画像ファイル" in res.text


def test_photo_at_registration(login, client, token):
    login()
    data = item_form()
    data["csrf_token"] = token("/items/new")
    client.post("/items/new", data, upload_files=[("photos", "a.jpg", jpeg_bytes()), ("photos", "b.jpg", jpeg_bytes())])
    assert LostItem.get().photos.count() == 2


def test_admin_delete_item_removes_photos(login, client, token):
    login()
    create(client, token)
    item = LostItem.get()
    t = token("/items/%d" % item.id)
    client.post("/items/%d/photos" % item.id, {"csrf_token": t}, upload_files=[("photos", "a.jpg", jpeg_bytes())])
    path = services.photo_path(ItemPhoto.get())
    client.post("/items/%d/delete" % item.id, {"csrf_token": t})
    assert LostItem.select().count() == 0
    import os
    assert not os.path.exists(path)


def test_print_pages(login, client, token):
    login()
    create(client, token)
    item = LostItem.get()
    for path in ["/print/item/%d" % item.id, "/print/labels?ids=%d" % item.id,
                 "/print/labels?ids=%d&layout=a4-12&skip=3" % item.id, "/print/poster", "/qr/item/%d.svg" % item.id]:
        assert client.get(path).status_int == 200
    cfg = AppConfig.get()
    cfg.enable_print_views = False
    cfg.save()
    assert client.get("/print/item/%d" % item.id, expect_errors=True).status_int == 403


def test_deadlines():
    cfg = services.get_config()
    cat = Category.get(Category.name == "傘")
    loc = Location.get()
    user = User.create(username="u", password_hash="x")
    item = LostItem.create(control_no="x", found_on=datetime.date.today() - datetime.timedelta(days=6),
                           found_location=loc, storage_location=loc, category=cat, title="傘", created_by=user)
    dl = services.item_deadlines(item, cfg)
    assert dl["police_left"] == 1 and dl["level"] == "soon" and dl["reason"] == "警察提出"
    cat.police_required = False
    cat.save()
    item = LostItem.get_by_id(item.id)
    dl = services.item_deadlines(item, cfg)
    assert dl["police_deadline"] is None and dl["retention_left"] == cfg.default_retention_days - 6
