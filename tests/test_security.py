# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""セキュリティ上の修正の回帰テスト"""
import datetime

from lostitemboard import security, services, web
from lostitemboard.models import AppConfig, AuditLog, Inquiry, ItemPhoto, LoginAttempt, LostItem, User
from lostitemboard.settings import settings

from .conftest import csrf_of, make_user
from .test_items import create


def test_security_headers(client):
    res = client.get("/login")
    csp = res.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'self'" in csp
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["Cache-Control"] == "no-store"


def test_no_inline_event_handlers_in_templates():
    import os
    import re
    from lostitemboard.settings import TEMPLATE_DIR
    for root, _, files in os.walk(TEMPLATE_DIR):
        for f in files:
            text = open(os.path.join(root, f), encoding="utf-8").read()
            assert not re.search(r"\son[a-z]+=", text), f
            assert "javascript:" not in text, f


def test_label_print_does_not_reflect_query(login, client, token):
    login()
    create(client, token)
    item = LostItem.get()
    res = client.get("/print/labels", {"ids": "%d,';alert(1);//" % item.id})
    assert "alert(1)" not in res.text
    assert "ids=%d" % item.id in res.text


def test_forwarded_for_is_ignored_by_default(client):
    make_user()
    res = client.get("/login")
    client.post("/login", {"username": "admin", "password": "wrong-password", "csrf_token": csrf_of(res)},
                extra_environ={"HTTP_X_FORWARDED_FOR": "203.0.113.9", "REMOTE_ADDR": "10.0.0.1"})
    assert AuditLog.select().order_by(AuditLog.id.desc()).first().ip_addr == "10.0.0.1"


def test_forwarded_for_trusted_when_enabled(client):
    make_user()
    settings.trust_proxy_headers = True
    try:
        res = client.get("/login")
        client.post("/login", {"username": "admin", "password": "wrong-password", "csrf_token": csrf_of(res)},
                    extra_environ={"HTTP_X_FORWARDED_FOR": "203.0.113.9", "REMOTE_ADDR": "10.0.0.1"})
        assert AuditLog.select().order_by(AuditLog.id.desc()).first().ip_addr == "203.0.113.9"
    finally:
        settings.trust_proxy_headers = False


def test_safe_local_path():
    assert web.safe_local_path("/items?x=1") == "/items?x=1"
    for bad in ("//evil.example", "/\\evil.example", "https://evil.example", "javascript:alert(1)", "/a\r\nb", ""):
        assert web.safe_local_path(bad) == "/"


def test_login_next_rejects_backslash(client):
    make_user()
    res = client.get("/login")
    res = client.post("/login", {"username": "admin", "password": "password123", "csrf_token": csrf_of(res),
                                 "next": "/\\evil.example"})
    assert res.headers["Location"].endswith("/")


def test_ip_based_lockout(client):
    make_user()
    for i in range(settings.login_max_failures * security.IP_FAILURE_FACTOR):
        LoginAttempt.create(username="user%d" % i, ip_addr="10.9.9.9", success=False)
    assert security.is_locked("admin", "10.9.9.9")
    assert not security.is_locked("admin", "10.0.0.1")
    res = client.get("/login")
    res = client.post("/login", {"username": "admin", "password": "password123", "csrf_token": csrf_of(res)},
                      extra_environ={"REMOTE_ADDR": "10.9.9.9"})
    assert res.status_int == 200 and "しばらくログインできません" in res.text


def test_legacy_password_hash_is_upgraded(client):
    import hashlib
    u = make_user()
    digest = hashlib.pbkdf2_hmac("sha256", b"password123", b"salt", 100_000).hex()
    u.password_hash = "salt:%s" % digest
    u.save()
    res = client.get("/login")
    res = client.post("/login", {"username": "admin", "password": "password123", "csrf_token": csrf_of(res)})
    assert res.status_int == 303
    u = User.get_by_id(u.id)
    assert u.password_hash.startswith("pbkdf2_sha256$")


def test_setup_token_required_when_configured(client):
    settings.setup_token = "s3cret-setup"
    try:
        res = client.get("/setup")
        assert "初期設定キー" in res.text
        form = {"username": "boss", "password": "password123", "password_confirm": "password123",
                "preset": "generic", "csrf_token": csrf_of(res)}
        res = client.post("/setup", dict(form, setup_token="wrong"))
        assert res.status_int == 200 and "初期設定キーが正しくありません" in res.text
        res = client.post("/setup", dict(form, setup_token="s3cret-setup"))
        assert res.status_int == 303
    finally:
        settings.setup_token = ""


def test_csv_formula_injection_is_neutralized(login, client, token):
    login()
    create(client, token, title='=HYPERLINK("http://evil.example","x")')
    text = client.get("/export.csv", {"view": "all"}).text
    assert "'=HYPERLINK" in text
    assert services.csv_safe("-1") == "'-1" and services.csv_safe(5) == 5 and services.csv_safe("ok") == "ok"


def test_non_image_with_image_extension_is_rejected(login, client, token):
    login()
    create(client, token)
    item = LostItem.get()
    t = token("/items/%d" % item.id)
    res = client.post("/items/%d/photos" % item.id, {"csrf_token": t},
                      upload_files=[("photos", "fake.png", b"<html><script>alert(1)</script></html>")]).follow()
    assert "画像ファイルとして読み取れません" in res.text
    assert ItemPhoto.select().count() == 0


def test_sniff_image():
    import os
    import tempfile
    from .conftest import jpeg_bytes
    fd, path = tempfile.mkstemp()
    os.close(fd)
    try:
        for data, ext in ((jpeg_bytes(), ".jpg"), (b"\x89PNG\r\n\x1a\n" + b"0" * 8, ".png"),
                          (b"GIF89a" + b"0" * 10, ".gif"), (b"RIFF0000WEBPVP8 ", ".webp"),
                          (b"\x00\x00\x00\x18ftypheic0000", ".heic"), (b"<svg></svg>", None)):
            with open(path, "wb") as f:
                f.write(data)
            assert services.sniff_image(path) == ext
    finally:
        os.remove(path)


def test_non_ascii_digits_do_not_crash(login, client, token):
    login()
    res = client.post("/inquiries/new", {"csrf_token": token("/inquiries/new"), "description": "傘", "category": "²"})
    assert res.status_int == 303
    assert Inquiry.get().category is None
    assert client.get("/items", {"category": "²"}).status_int == 200


def test_request_size_limit(login, client, token):
    login()
    old = settings.max_request_mb
    settings.max_request_mb = 1
    try:
        res = client.post("/items/new", {"csrf_token": token("/items/new"), "pad": "x" * (1024 * 1024 + 10)},
                          expect_errors=True)
        assert res.status_int == 413
    finally:
        settings.max_request_mb = old


def test_public_qr_requires_login(client):
    make_user()
    assert client.get("/qr/public.svg").status_int == 303


def test_control_no_after_9999():
    cfg = AppConfig.get()
    today = datetime.date(2026, 5, 1)
    from lostitemboard.models import Category, Location
    common = dict(found_on=today, title="x", category=Category.select().first(),
                  found_location=Location.select().first(), storage_location=Location.select().first())
    LostItem.create(control_no="26-9999", **common)
    LostItem.create(control_no="26-10000", **common)
    assert services.next_control_no(today, cfg) == "26-10001"


def test_purge_clears_contact_memo_and_inquiry_ip():
    cfg = AppConfig.get()
    cfg.inquiry_contact_retention_days = 30
    cfg.save()
    from lostitemboard.models import Category, Location
    old = services.now() - datetime.timedelta(days=40)
    item = LostItem.create(control_no="26-0001", found_on=old.date(), title="x", category=Category.select().first(),
                           found_location=Location.select().first(), storage_location=Location.select().first(),
                           status="returned", closed_at=old, contact_memo="山田 090-0000-0000")
    inq = Inquiry.create(description="傘", contact="090", ip_addr="10.0.0.5", status="closed", closed_at=old)
    res = services.purge_expired(cfg, force=True)
    assert res["contact_memos"] == 1 and res["inquiries"] == 1
    assert LostItem.get_by_id(item.id).contact_memo is None
    inq = Inquiry.get_by_id(inq.id)
    assert inq.contact is None and inq.ip_addr is None


def test_source_link_in_footer(login, client):
    login()
    assert settings.source_url in client.get("/").text
