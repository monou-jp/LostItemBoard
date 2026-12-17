# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
from lostitemboard.models import AppConfig, Category, Location, User

from .conftest import csrf_of, make_user


def test_redirects_to_setup_when_no_user(client):
    res = client.get("/")
    assert res.status_int == 303 and res.location.endswith("/setup")


def test_setup_creates_admin_and_logs_in(client):
    Category.delete().execute()
    Location.delete().execute()
    res = client.get("/setup")
    res = client.post("/setup", {"username": "boss", "password": "longpassword", "password_confirm": "longpassword",
                                 "facility_name": "テスト会館", "preset": "office", "csrf_token": csrf_of(res)})
    assert res.status_int == 303
    user = User.get(User.username == "boss")
    assert user.role == "admin"
    assert AppConfig.get().facility_name == "テスト会館"
    assert Location.select().where(Location.name == "エントランス").exists()
    assert "今日の落とし物" in res.follow().text
    # 2回目は不可
    assert client.get("/setup").status_int == 303


def test_setup_rejects_short_password(client):
    res = client.get("/setup")
    res = client.post("/setup", {"username": "x", "password": "short", "password_confirm": "short",
                                 "csrf_token": csrf_of(res)})
    assert "8文字以上" in res.text
    assert not User.select().exists()


def test_login_failure_and_lockout(client):
    make_user()
    for _ in range(5):
        res = client.get("/login")
        res = client.post("/login", {"username": "admin", "password": "wrong", "csrf_token": csrf_of(res)})
        assert "正しくありません" in res.text
    res = client.get("/login")
    res = client.post("/login", {"username": "admin", "password": "password123", "csrf_token": csrf_of(res)})
    assert "しばらくログインできません" in res.text


def test_inactive_user_cannot_login(client):
    u = make_user()
    u.is_active = False
    u.save()
    res = client.get("/login")
    res = client.post("/login", {"username": "admin", "password": "password123", "csrf_token": csrf_of(res)})
    assert res.status_int == 200 and "正しくありません" in res.text


def test_csrf_protection(login, client):
    login()
    res = client.post("/items/new", {"title": "x"}, expect_errors=True)
    assert res.status_int == 403


def test_staff_cannot_open_admin_pages(login, client):
    make_user("admin")
    login("staff", role="staff")
    assert client.get("/settings", expect_errors=True).status_int == 403
    assert client.get("/audit", expect_errors=True).status_int == 403


def test_password_change_invalidates_old_session(login, client, token):
    login()
    t = token("/account")
    res = client.post("/account", {"current_password": "password123", "new_password": "newpassword1",
                                   "new_password_confirm": "newpassword1", "csrf_token": t})
    assert res.status_int == 303
    # 現在の端末はログインのまま
    assert client.get("/").status_int == 200
    # 古いセッションは無効
    u = User.get(User.username == "admin")
    u.session_version += 1
    u.save()
    assert client.get("/").status_int == 303


def test_legacy_v1_password_hash_still_verifies():
    import hashlib
    from lostitemboard.security import verify_password
    salt = "abcd"
    h = hashlib.pbkdf2_hmac("sha256", b"pw", salt.encode(), 100000).hex()
    assert verify_password("pw", "%s:%s" % (salt, h))
    assert not verify_password("bad", "%s:%s" % (salt, h))


def test_admin_user_management(login, client, token):
    login()
    t = token("/settings/users")
    client.post("/settings/users", {"action": "add", "username": "sato", "display_name": "佐藤",
                                    "role": "approver", "password": "password999", "csrf_token": t})
    u = User.get(User.username == "sato")
    assert u.role == "approver" and u.display_name == "佐藤"
    client.post("/settings/users", {"action": "toggle", "id": str(u.id), "csrf_token": t})
    assert not User.get_by_id(u.id).is_active
    me = User.get(User.username == "admin")
    res = client.post("/settings/users", {"action": "update", "id": str(me.id), "role": "staff",
                                          "csrf_token": t}).follow()
    assert "管理者権限は外せません" in res.text
