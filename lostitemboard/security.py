# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""パスワード・セッション・CSRF・ログイン試行制限（標準ライブラリのみ）"""
import base64
import datetime
import hashlib
import hmac
import json
import secrets
import time

from .settings import settings

PBKDF2_ITERATIONS = 200_000


# ---- password ---------------------------------------------------------
def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode(), PBKDF2_ITERATIONS)
    return "pbkdf2_sha256$%d$%s$%s" % (PBKDF2_ITERATIONS, salt, digest.hex())


def verify_password(password, stored):
    if not stored or password is None:
        return False
    try:
        if stored.startswith("pbkdf2_sha256$"):
            _, iters, salt, digest = stored.split("$")
            iters = int(iters)
        else:  # v1 形式 "salt:hash" (100000回)
            salt, digest = stored.split(":")
            iters = 100_000
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode(), iters)
    return hmac.compare_digest(check.hex(), digest)


_DUMMY_HASH = None


def dummy_verify(password):
    """存在しないユーザーでも同じ時間をかけて照合し、応答時間からユーザー名を推測されにくくする。"""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_hex(8))
    verify_password(password or "", _DUMMY_HASH)
    return False


def needs_rehash(stored):
    """旧形式や反復回数が少ないハッシュなら True（ログイン成功時に作り直す）"""
    if not stored or not stored.startswith("pbkdf2_sha256$"):
        return True
    try:
        return int(stored.split("$")[1]) < PBKDF2_ITERATIONS
    except (IndexError, ValueError):
        return True


def password_problems(password):
    if not password or len(password) < 8:
        return "パスワードは8文字以上にしてください。"
    if len(password) > 256:
        return "パスワードは256文字以内にしてください。"
    return None


# ---- signed values ----------------------------------------------------
def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text):
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def sign(payload, purpose="session"):
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    mac = hmac.new((settings.secret_key + purpose).encode(), body.encode(), hashlib.sha256).digest()
    return body + "." + _b64(mac)


def unsign(token, purpose="session", max_age=None):
    if not token or "." not in token:
        return None
    body, mac = token.rsplit(".", 1)
    expected = hmac.new((settings.secret_key + purpose).encode(), body.encode(), hashlib.sha256).digest()
    try:
        if not hmac.compare_digest(_unb64(mac), expected):
            return None
        data = json.loads(_unb64(body).decode("utf-8"))
    except Exception:
        return None
    if max_age is not None and time.time() - data.get("t", 0) > max_age:
        return None
    return data


def constant_time_equals(a, b):
    return hmac.compare_digest(str(a or "").encode("utf-8"), str(b or "").encode("utf-8"))


def new_csrf_token():
    return secrets.token_urlsafe(24)


# ---- login throttling -------------------------------------------------
# 同じ IP アドレスからの失敗は、ユーザー名を変えても合計でこの倍数まで
IP_FAILURE_FACTOR = 4


def is_locked(username, ip_addr=None):
    """ユーザー名ごと、および送信元 IP ごとの連続失敗でロックする。"""
    from .models import LoginAttempt
    since = datetime.datetime.now() - datetime.timedelta(minutes=settings.login_lock_minutes)
    recent = LoginAttempt.select().where((LoginAttempt.created_at >= since) & (LoginAttempt.success == False))  # noqa: E712
    if recent.where(LoginAttempt.username == username).count() >= settings.login_max_failures:
        return True
    if ip_addr and recent.where(LoginAttempt.ip_addr == ip_addr).count() >= settings.login_max_failures * IP_FAILURE_FACTOR:
        return True
    return False


def clear_failures(username):
    """ログインロックを解除する（管理コマンド用）"""
    from .models import LoginAttempt
    return LoginAttempt.delete().where((LoginAttempt.username == username) & (LoginAttempt.success == False)).execute()  # noqa: E712


def record_attempt(username, ip_addr, success):
    from .models import LoginAttempt
    LoginAttempt.create(username=username[:150], ip_addr=ip_addr, success=success)
    if success:
        LoginAttempt.delete().where((LoginAttempt.username == username) & (LoginAttempt.success == False)).execute()  # noqa: E712
    # 古い記録の掃除
    old = datetime.datetime.now() - datetime.timedelta(days=7)
    LoginAttempt.delete().where(LoginAttempt.created_at < old).execute()
