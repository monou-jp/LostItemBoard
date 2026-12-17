# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
import io
import os
import re
import shutil
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# テスト用の保存先（実データを汚さない）
_TMP = tempfile.mkdtemp(prefix="lib-test-")
os.environ["LIB_APP_DATA_DIR"] = _TMP
# 手元の config.ini（デモ設定など）の影響を受けないようにする
os.environ["LIB_CONFIG"] = os.path.join(_TMP, "no-config.ini")
os.environ["LIB_DEMO_ENABLED"] = "false"
os.environ["LIB_SECURITY_SECRET_KEY"] = "test-secret"

from webtest import TestApp  # noqa: E402

from lostitemboard import security, services, web  # noqa: E402
from lostitemboard.models import User, db  # noqa: E402
from lostitemboard.settings import settings  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    settings.demo_mode = False
    if db.obj is not None and not db.is_closed():
        db.close()
    for f in os.listdir(_TMP):
        p = os.path.join(_TMP, f)
        if os.path.isdir(p):
            shutil.rmtree(p)
        else:
            os.remove(p)
    web._state["db_ready"] = False
    web.init_database()
    services.apply_preset("medical")
    yield
    db.close()


@pytest.fixture
def client():
    return TestApp(web.app)


def csrf_of(res):
    m = re.search(r'name="csrf_token" value="([^"]+)"', res.text)
    assert m, "csrf token not found"
    return m.group(1)


def make_user(username="admin", password="password123", role="admin"):
    return User.create(username=username, password_hash=security.hash_password(password), role=role,
                       display_name=username)


@pytest.fixture
def login(client):
    def _login(username="admin", password="password123", role="admin"):
        if not User.select().where(User.username == username).exists():
            make_user(username, password, role)
        res = client.get("/login")
        res = client.post("/login", {"username": username, "password": password, "csrf_token": csrf_of(res)})
        assert res.status_int == 303, res.text[:500]
        return client
    return _login


@pytest.fixture
def token(client):
    def _token(path="/"):
        return csrf_of(client.get(path))
    return _token


def jpeg_bytes():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (3000, 2000), (200, 30, 30)).save(buf, "JPEG")
    return buf.getvalue()
