# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""CGI / WSGI の設置形態ごとの URL 解決、マイグレーション、デモリセット"""
import os
import sqlite3

from webtest import TestApp

from lostitemboard import demo, web
from lostitemboard.models import LostItem, User, make_database, migrate_schema
from lostitemboard.settings import settings

from .conftest import make_user


def _env(**kw):
    return {k: v for k, v in kw.items()}


def test_cgi_pretty_url_base_path():
    make_user()
    app = TestApp(web.app, extra_environ=_env(SCRIPT_NAME="/lost/index.py", REQUEST_URI="/lost/login",
                                              **{"wsgi.run_once": True}))
    res = app.get("/login")
    assert 'action="/lost/login"' in res.text
    assert 'href="/lost/static/css/app.css' in res.text
    assert "Path=/lost/" in res.headers.get("Set-Cookie")
    assert "CGI" in res.text


def test_cgi_plain_url_base_path():
    make_user()
    app = TestApp(web.app, extra_environ=_env(SCRIPT_NAME="/lost/index.py", REQUEST_URI="/lost/index.py/login",
                                              **{"wsgi.run_once": True}))
    res = app.get("/login")
    assert 'action="/lost/index.py/login"' in res.text
    # 静的ファイルは Apache が直接配信する場所
    assert 'href="/lost/static/css/app.css' in res.text


def test_wsgi_mount_point():
    make_user()
    app = TestApp(web.app, extra_environ=_env(SCRIPT_NAME="/lostitems"))
    res = app.get("/login")
    assert 'action="/lostitems/login"' in res.text
    assert 'href="/lostitems/static/css/app.css' in res.text
    assert "WSGI" in res.text
    assert app.get("/static/css/app.css").status_int == 200


def test_static_path_traversal_blocked(client):
    assert client.get("/static/../lostitemboard/settings.py", expect_errors=True).status_int in (403, 404)


def test_migration_adds_missing_columns(tmp_path):
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    # v1 相当の古い lostitem テーブル（列が少ない）
    con.execute("CREATE TABLE lostitem (id INTEGER PRIMARY KEY, found_on DATE, title VARCHAR(255), "
                "found_location_id INTEGER, category_id INTEGER, storage_location_id INTEGER, status VARCHAR(255))")
    con.commit()
    con.close()
    database = make_database(path)
    from lostitemboard.models import db
    original = db.obj
    db.initialize(database)
    try:
        assert migrate_schema(database)
        cols = {c.name for c in database.get_columns("lostitem")}
        assert {"control_no", "cash_amount", "finder_rights", "is_public"} <= cols
        assert not migrate_schema(database)  # 2回目は何もしない
    finally:
        database.close()
        db.initialize(original)


def test_demo_rebuild_and_banner():
    settings.demo_mode = True
    try:
        demo.rebuild()
        assert User.select().where(User.username == "staff").exists()
        assert LostItem.select().count() == len(demo.SAMPLES)
        assert demo.next_reset_at() is not None
        assert not demo.reset_if_due()  # 期限内は何もしない
        app = TestApp(web.app, extra_environ={"wsgi.run_once": True})
        res = app.get("/login")
        assert "デモ環境" in res.text and "CGIで動作中" in res.text and "demo-admin" in res.text
        # 写真アップロード不可
        from lostitemboard import services
        import pytest
        with pytest.raises(services.ValidationError):
            services.save_photo(LostItem.get(), None, None, services.get_config())
    finally:
        settings.demo_mode = False


def test_demo_reset_when_due():
    settings.demo_mode = True
    try:
        demo.rebuild()
        LostItem.delete().execute()
        stamp = os.path.join(settings.data_dir, "demo_reset.stamp")
        old = os.path.getmtime(stamp) - settings.demo_reset_hours * 3600 - 10
        os.utime(stamp, (old, old))
        assert demo.reset_if_due()
        assert LostItem.select().count() == len(demo.SAMPLES)
    finally:
        settings.demo_mode = False


def test_health(client):
    assert client.get("/api/health").json["status"] == "ok"
