# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
import datetime
import time

from lostitemboard import security, services
from lostitemboard.models import AppConfig, Category, Inquiry, Location, LostItem, User

from .conftest import csrf_of


def _item(title, cat_name, valuable=False, public=True, days=0):
    loc = Location.get()
    return LostItem.create(control_no="T-%d" % (LostItem.select().count() + 1), found_on=datetime.date.today() - datetime.timedelta(days=days),
                           found_location=loc, storage_location=loc, category=Category.get(Category.name == cat_name),
                           title=title, is_valuable=valuable, is_public=public)


def enable_public():
    cfg = AppConfig.get()
    cfg.public_enabled = True
    cfg.save()


def test_public_page_off_by_default(client):
    assert client.get("/public", expect_errors=True).status_int == 404


def test_public_list_hides_valuable_and_private(client):
    enable_public()
    _item("紺色の折りたたみ傘", "傘")
    _item("ルイヴィトンの財布", "現金・財布", valuable=True)
    _item("非公開の物", "傘", public=False)
    _item("古い物", "傘", days=400)
    res = client.get("/public")
    assert "紺色の折りたたみ傘" in res.text
    assert "ルイヴィトン" not in res.text and "現金・財布（詳細は窓口で確認）" in res.text
    assert "非公開の物" not in res.text and "古い物" not in res.text


def test_public_inquiry_flow(client):
    enable_public()
    res = client.get("/public/inquiry")
    form = {"csrf_token": csrf_of(res), "description": "黒いスマホ", "contact": "090", "agree": "1",
            "form_stamp": security.sign({"t": time.time() - 10}, "form")}
    res = client.post("/public/inquiry", form)
    assert res.status_int == 303 and res.location.endswith("/public/thanks")
    inq = Inquiry.get()
    assert inq.channel == "web" and inq.status == "new"


def test_public_inquiry_bot_protection(client):
    enable_public()
    res = client.get("/public/inquiry")
    tok = csrf_of(res)
    # 早すぎる送信
    res = client.post("/public/inquiry", {"csrf_token": tok, "description": "x", "contact": "y", "agree": "1",
                                          "form_stamp": security.sign({"t": time.time()}, "form")})
    assert "早すぎます" in res.text
    # ハニーポット
    client.post("/public/inquiry", {"csrf_token": tok, "description": "x", "contact": "y", "agree": "1",
                                    "website": "spam", "form_stamp": security.sign({"t": time.time() - 10}, "form")})
    assert Inquiry.select().count() == 0


def test_matching():
    phone = _item("スマートフォン（黒）", "スマートフォン・電子機器")
    phone.description = "手帳型ケース。画面にひび"
    phone.save()
    _item("茶色の長財布", "現金・財布")
    inq = Inquiry.create(description="黒いスマートフォン、手帳型のケース", lost_on=datetime.date.today(),
                         category=Category.get(Category.name == "スマートフォン・電子機器"))
    matches = services.match_items_for_inquiry(inq)
    assert matches and matches[0][1].id == phone.id
    assert all(m[1].title != "茶色の長財布" for m in matches)
    assert services.match_inquiries_for_item(phone)[0][1].id == inq.id


def test_staff_inquiry_and_link(login, client, token):
    login()
    item = _item("紺色の傘", "傘")
    t = token("/inquiries/new")
    res = client.post("/inquiries/new", {"csrf_token": t, "channel": "phone", "description": "紺色の傘",
                                         "category": str(Category.get(Category.name == "傘").id)})
    inq = Inquiry.get()
    page = res.follow()
    assert "紺色の傘" in page.text and "これと紐付け" in page.text
    client.post("/inquiries/%d" % inq.id, {"csrf_token": t, "matched_item": str(item.id)})
    inq = Inquiry.get_by_id(inq.id)
    assert inq.matched_item_id == item.id and inq.status == "found"


def test_purge_contact_after_retention():
    cfg = services.get_config()
    old = datetime.datetime.now() - datetime.timedelta(days=cfg.inquiry_contact_retention_days + 1)
    inq = Inquiry.create(description="x", contact="090-1111", status="closed", closed_at=old)
    keep = Inquiry.create(description="y", contact="090-2222", status="new")
    services.purge_expired(cfg, force=True)
    assert Inquiry.get_by_id(inq.id).contact is None and Inquiry.get_by_id(inq.id).contact_purged
    assert Inquiry.get_by_id(keep.id).contact == "090-2222"


def test_stats_page(login, client):
    login()
    _item("傘", "傘")
    res = client.get("/stats")
    assert "月別の件数" in res.text


def test_settings_save(login, client, token):
    login()
    t = token("/settings?tab=rules")
    client.post("/settings", {"csrf_token": t, "tab": "rules", "police_deadline_days": "10",
                              "has_police_deadline_enabled": "1", "has_enable_approval_for_police": "1",
                              "enable_approval_for_police": "1"})
    cfg = AppConfig.get()
    assert cfg.police_deadline_days == 10 and not cfg.police_deadline_enabled and cfg.enable_approval_for_police
    res = client.post("/settings", {"csrf_token": t, "tab": "rules", "police_deadline_days": "0"})
    assert "入力値に誤り" in res.text
    assert User.select().count() == 1
