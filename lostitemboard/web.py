# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""Bottle アプリケーション本体（WSGI / CGI 共通）"""
import datetime
import functools
import math
import os
import posixpath
import time
import urllib.parse

import bottle
from bottle import Bottle, HTTPError, HTTPResponse, request, response
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import APP_NAME, __version__, constants as C, demo, security, services
from .models import (
    AuditLog, Category, Inquiry, ItemPhoto, ItemStatusLog, Location, LostItem, User, db, make_database, migrate_schema,
)
from .services import ValidationError
from .settings import STATIC_DIR, TEMPLATE_DIR, settings

bottle.BaseRequest.MEMFILE_MAX = 1024 * 1024  # フォーム本文の上限
app = Bottle()
PER_PAGE = 50

SESSION_COOKIE = "lib_session"
CSRF_COOKIE = "lib_csrf"
FLASH_COOKIE = "lib_flash"

_state = {"db_ready": False}

# インラインスクリプトは使わない（イベント処理は static/js/app.js に集約）
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
       "frame-ancestors 'self'")


# ======================================================================
# 実行環境・URL
# ======================================================================
def is_cgi():
    # CGIHandler は wsgi.run_once=True を設定する（wsgiref の開発サーバーは False）
    return bool(request.environ.get("wsgi.run_once"))


def runtime_label():
    if settings.demo_mode:
        return "CGI（デモ）" if is_cgi() else "WSGI（デモ）"
    return "CGI" if is_cgi() else "WSGI"


def _script_name():
    return request.environ.get("SCRIPT_NAME", "").rstrip("/")


def base_path():
    """アプリのURL先頭パス。

    - WSGI: SCRIPT_NAME（マウント位置）
    - CGI + mod_rewrite で index.py を隠している場合: index.py のあるディレクトリ
    - CGI で /dir/index.py/items のようにアクセスしている場合: /dir/index.py
    """
    if settings.base_path:
        return settings.base_path
    script = _script_name()
    if script.endswith((".py", ".cgi")):
        uri = request.environ.get("REQUEST_URI", "")
        if not uri.startswith(script):
            return posixpath.dirname(script).rstrip("/")
    return script


def app_root():
    """静的ファイル・Cookie のパス用（index.py のあるディレクトリ）"""
    script = _script_name()
    if script.endswith((".py", ".cgi")):
        return posixpath.dirname(script).rstrip("/")
    return base_path()


def url(path="/", **query):
    q = {k: v for k, v in query.items() if v not in (None, "")}
    u = base_path() + path
    if q:
        u += "?" + urllib.parse.urlencode(q)
    return u


def static_url(path):
    return "%s/static/%s?v=%s" % (app_root(), path, __version__)


def external_url(path="/"):
    """QRコード等に使う絶対URL"""
    if settings.public_url:
        return settings.public_url + path
    parts = request.urlparts
    return "%s://%s%s" % (parts.scheme, parts.netloc, url(path))


def cookie_path():
    return (app_root() or "") + "/"


def redirect(path, **query):
    target = path if path.startswith(("http://", "https://")) else url(path, **query)
    bottle.redirect(target, 303)


def safe_local_path(path, default="/"):
    """リダイレクト先として安全なアプリ内パスか確認する（open redirect 対策）"""
    path = path or ""
    if (not path.startswith("/") or path.startswith("//") or "\\" in path
            or any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in path)):
        return default
    return path


def form_data():
    """フォーム値を文字列の dict で取得（日本語の文字化け対策）"""
    out = {}
    for key in request.forms.keys():
        out[key] = request.forms.getunicode(key, default="", encoding="utf-8")
    return out


def query_data():
    return {k: request.query.getunicode(k, default="", encoding="utf-8") for k in request.query.keys()}


# ======================================================================
# DB 接続・リクエスト前処理
# ======================================================================
def init_database(database=None):
    os.makedirs(settings.data_dir, exist_ok=True)
    os.makedirs(settings.upload_dir, exist_ok=True)
    if database is None:
        database = make_database(settings.db_path, settings.sqlite_journal_mode)
    db.initialize(database)
    db.connect(reuse_if_open=True)
    migrate_schema(database)
    _state["db_ready"] = True
    return database


_PROXY_HEADERS = ("HTTP_X_FORWARDED_FOR", "HTTP_X_FORWARDED_PROTO", "HTTP_X_FORWARDED_HOST", "HTTP_X_REAL_IP")


@app.hook("before_request")
def _before():
    env = request.environ
    env["lib.start"] = time.time()
    # 信頼できるリバースプロキシ配下でなければ X-Forwarded-* を捨てる
    # （Bottle の remote_addr / urlparts はこれらを参照するため、偽装で IP 制限や監査ログをすり抜けられる）
    if not settings.trust_proxy_headers:
        for key in _PROXY_HEADERS:
            env.pop(key, None)
    if request.content_length > settings.max_request_mb * 1024 * 1024:
        raise HTTPError(413, "送信データが大きすぎます（上限 %d MB）。写真の枚数を減らしてください。" % settings.max_request_mb)
    if request.path.startswith("/static/"):
        return
    if settings.demo_mode:
        demo.reset_if_due()
    if not _state["db_ready"] or db.obj is None:
        init_database()
    db.connect(reuse_if_open=True)


@app.hook("after_request")
def _after():
    response.set_header("X-Content-Type-Options", "nosniff")
    response.set_header("X-Frame-Options", "SAMEORIGIN")
    response.set_header("Referrer-Policy", "same-origin")
    if not request.path.startswith("/static/"):
        response.set_header("Content-Security-Policy", CSP)
        if not response.get_header("Cache-Control"):
            response.set_header("Cache-Control", "no-store")
    if not _state.get("keep_connection") and db.obj is not None and not db.is_closed():
        db.close()


# ======================================================================
# セッション・CSRF・フラッシュ
# ======================================================================
def _set_cookie(name, value, max_age=None):
    opts = dict(path=cookie_path(), httponly=True, samesite="lax")
    if settings.cookie_secure or request.urlparts.scheme == "https":
        opts["secure"] = True
    if max_age is not None:
        opts["max_age"] = max_age
    response.set_cookie(name, value, **opts)


def current_user():
    env = request.environ
    if "lib.user" in env:
        return env["lib.user"]
    user = None
    data = security.unsign(request.get_cookie(SESSION_COOKIE), "session", max_age=settings.session_hours * 3600)
    if data:
        u = User.get_or_none(User.id == data.get("u"))
        if u and u.is_active and u.session_version == data.get("v"):
            user = u
    env["lib.user"] = user
    return user


def login_user(user):
    _set_cookie(SESSION_COOKIE, security.sign({"u": user.id, "v": user.session_version, "t": int(time.time())}))
    request.environ["lib.user"] = user


def logout_user():
    response.delete_cookie(SESSION_COOKIE, path=cookie_path())
    request.environ["lib.user"] = None


def csrf_token():
    env = request.environ
    if "lib.csrf" not in env:
        token = security.unsign(request.get_cookie(CSRF_COOKIE), "csrf")
        token = token.get("k") if isinstance(token, dict) else None
        if not token:
            token = security.new_csrf_token()
            _set_cookie(CSRF_COOKIE, security.sign({"k": token}, "csrf"))
        env["lib.csrf"] = token
    return env["lib.csrf"]


def verify_csrf():
    data = security.unsign(request.get_cookie(CSRF_COOKIE), "csrf")
    sent = request.forms.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not data or not sent or data.get("k") != sent:
        raise HTTPError(403, "フォームの有効期限が切れました。画面を再読み込みしてからやり直してください。")


def flash(message, category="success"):
    msgs = request.environ.setdefault("lib.flash_out", [])
    msgs.append([category, message])
    _set_cookie(FLASH_COOKIE, security.sign({"m": msgs, "t": int(time.time())}, "flash"))


def pop_flashes():
    data = security.unsign(request.get_cookie(FLASH_COOKIE), "flash", max_age=300)
    if request.get_cookie(FLASH_COOKIE):
        response.delete_cookie(FLASH_COOKIE, path=cookie_path())
    return (data or {}).get("m", [])


# ======================================================================
# 権限デコレータ
# ======================================================================
def login_required(func):
    @functools.wraps(func)
    def wrapper(*a, **kw):
        if not current_user():
            if not User.select().exists():
                redirect("/setup")
            redirect("/login", next=request.fullpath[len(base_path()):] if request.method == "GET" else None)
        return func(*a, **kw)
    return wrapper


def role_required(role):
    def deco(func):
        @functools.wraps(func)
        @login_required
        def wrapper(*a, **kw):
            u = current_user()
            if (role == "admin" and not u.is_admin) or (role == "approver" and not u.is_approver):
                raise HTTPError(403, "この操作を行う権限がありません。")
            return func(*a, **kw)
        return wrapper
    return deco


admin_required = role_required("admin")


def demo_guard(message="デモ環境ではこの操作はできません。"):
    if settings.demo_mode:
        raise HTTPError(403, message)


# ======================================================================
# テンプレート
# ======================================================================
def _fmt_date(value, fmt="%Y/%m/%d"):
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = datetime.date.fromisoformat(value[:10])
        except ValueError:
            return value
    return value.strftime(fmt)


WEEKDAYS = "月火水木金土日"


def _fmt_date_w(value):
    if not value:
        return ""
    return "%s（%s）" % (_fmt_date(value), WEEKDAYS[value.weekday()])


def _fmt_dt(value, fmt="%Y/%m/%d %H:%M"):
    return value.strftime(fmt) if value else ""


def _yen(value):
    return "" if value is None else "{:,}円".format(value)


def _days_label(left):
    if left is None:
        return ""
    if left < 0:
        return "%d日超過" % -left
    if left == 0:
        return "今日まで"
    return "あと%d日" % left


jinja = Environment(loader=FileSystemLoader(TEMPLATE_DIR), autoescape=select_autoescape(["html", "xml"]),
                    trim_blocks=True, lstrip_blocks=True)
jinja.filters.update(date=_fmt_date, date_w=_fmt_date_w, dt=_fmt_dt, yen=_yen, days_label=_days_label)
jinja.globals.update(url=url, static=static_url, C=C, APP_NAME=APP_NAME, VERSION=__version__,
                     public_label=services.public_label)


def render(tpl, **ctx):
    user = current_user()
    config = services.get_config() if db.obj is not None and _state["db_ready"] else None
    ctx.setdefault("current_user", user)
    ctx.setdefault("config", config)
    ctx.update(
        settings=settings, today=services.today(), csrf_token=csrf_token(), request=request,
        flashes=pop_flashes(), runtime=runtime_label(), is_cgi=is_cgi(),
        demo_next_reset=demo.next_reset_at() if settings.demo_mode else None,
        demo_users=demo.DEMO_USERS if settings.demo_mode else [],
        nav_counts=_nav_counts(user, config) if user else {},
        current_path=request.path, query=query_data(),
    )
    response.content_type = "text/html; charset=utf-8"
    return jinja.get_template(tpl).render(**ctx)


def _nav_counts(user, config):
    try:
        return {
            "pending": LostItem.select().where(LostItem.status.in_(C.PENDING_STATUSES)).count(),
            "inquiries": Inquiry.select().where(Inquiry.status == "new").count(),
        }
    except Exception:
        return {}


def paginate(query, page, per_page=PER_PAGE):
    if isinstance(query, list):
        total = len(query)
        pages = max(1, math.ceil(total / per_page))
        page = min(max(1, page), pages)
        return query[(page - 1) * per_page: page * per_page], {"page": page, "pages": pages, "total": total}
    total = query.count()
    pages = max(1, math.ceil(total / per_page))
    page = min(max(1, page), pages)
    return list(query.paginate(page, per_page)), {"page": page, "pages": pages, "total": total}


def _int(value, default=1):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@app.error(403)
@app.error(404)
@app.error(405)
@app.error(413)
@app.error(500)
def _error(err):
    try:
        if not _state["db_ready"]:
            init_database()
        detail = err.body if isinstance(err.body, str) and err.status_code != 500 else None
        if err.status_code == 500 and settings.debug:
            detail = "%s\n%s" % (err.exception, err.traceback)
        return render("error.html", code=err.status_code, detail=detail)
    except Exception:
        return "<h1>%d</h1><p>%s</p>" % (err.status_code, "エラーが発生しました。")


# ======================================================================
# 静的ファイル（WSGI用。CGI では Apache が直接配信する）
# ======================================================================
@app.get("/static/<path:path>")
def static(path):
    resp = bottle.static_file(path, root=STATIC_DIR)
    resp.set_header("Cache-Control", "public, max-age=604800")
    return resp


@app.get("/api/health")
def health():
    return {"system": APP_NAME, "version": __version__, "runtime": runtime_label(), "status": "ok",
            "demo": settings.demo_mode}


# ======================================================================
# 初期設定・ログイン
# ======================================================================
@app.get("/")
def home():
    if not User.select().exists():
        redirect("/setup")
    if not current_user():
        redirect("/login")
    return dashboard()


@app.route("/setup", method=["GET", "POST"])
def setup():
    if User.select().exists():
        redirect("/login")
    errors, data = [], {}
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        username = (data.get("username") or "").strip()[:50]
        pw = data.get("password") or ""
        if not username:
            errors.append("ユーザー名を入力してください。")
        if settings.setup_token and not security.constant_time_equals(data.get("setup_token"), settings.setup_token):
            errors.append("初期設定キーが正しくありません（config.ini の [security] setup_token）。")
        prob = security.password_problems(pw)
        if prob:
            errors.append(prob)
        if pw != data.get("password_confirm"):
            errors.append("確認用パスワードが一致しません。")
        if not errors:
            with db.atomic():
                if User.select().exists():  # 同時に初期設定された場合
                    redirect("/login")
                user = User.create(username=username, display_name=(data.get("display_name") or "").strip()[:50],
                                   password_hash=security.hash_password(pw), role="admin")
                services.apply_preset(data.get("preset") or "generic")
                cfg = services.get_config()
                cfg.facility_name = (data.get("facility_name") or "").strip()
                cfg.save()
                services.log_audit(user, "setup", summary="初期設定（%s）" % C.PRESETS.get(data.get("preset"), {}).get("label", ""), req=request)
            login_user(user)
            flash("初期設定が完了しました。カテゴリ・場所は「設定」から変更できます。")
            redirect("/")
    return render("setup.html", errors=errors, data=data)


@app.route("/login", method=["GET", "POST"])
def login():
    if not User.select().exists():
        redirect("/setup")
    error = None
    username = ""
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        username = (data.get("username") or "").strip()[:150]
        password = data.get("password") or ""
        if security.is_locked(username, request.remote_addr):
            error = "ログインに続けて失敗したため、しばらくログインできません。%d分ほど待ってからお試しください。" % settings.login_lock_minutes
        else:
            user = User.get_or_none(User.username == username) if username else None
            if user is None:
                ok = security.dummy_verify(password)
            else:
                ok = security.verify_password(password, user.password_hash)
            if user and user.is_active and ok:
                security.record_attempt(username, request.remote_addr, True)
                if security.needs_rehash(user.password_hash):
                    user.password_hash = security.hash_password(password)
                user.last_login_at = services.now()
                user.save()
                login_user(user)
                services.log_audit(user, "login", req=request)
                redirect(safe_local_path(data.get("next")))
            security.record_attempt(username, request.remote_addr, False)
            services.log_audit(None, "login_failed", "User", None, username[:50], req=request)
            error = "ユーザー名またはパスワードが正しくありません。"
    return render("login.html", error=error, username=username,
                  next=safe_local_path(request.query.getunicode("next", default=""), default=""))


@app.post("/logout")
def logout():
    verify_csrf()
    user = current_user()
    if user:
        services.log_audit(user, "logout", req=request)
    logout_user()
    redirect("/login")


# ======================================================================
# ダッシュボード
# ======================================================================
@login_required
def dashboard():
    config = services.get_config()
    # 保持期限切れの個人情報の削除（1日1回。cron 不要で CGI でも動くよう、誰かがホームを開いたときに実行）
    services.purge_expired(config)
    return render("dashboard.html", d=services.dashboard(config))


# ======================================================================
# 物品
# ======================================================================
def _masters():
    return {
        "categories": list(Category.select().where(Category.is_active == True).order_by(Category.sort_order, Category.id)),  # noqa: E712
        "found_locations": list(Location.select().where((Location.is_active == True) & (Location.is_found == True)).order_by(Location.sort_order, Location.id)),  # noqa: E712
        "storage_locations": list(Location.select().where((Location.is_active == True) & (Location.is_storage == True)).order_by(Location.sort_order, Location.id)),  # noqa: E712
    }


def _get_item(item_id):
    item = LostItem.get_or_none(LostItem.id == item_id)
    if item is None:
        raise HTTPError(404, "指定された物品が見つかりません。")
    return item


@app.get("/items")
@login_required
def items_list():
    config = services.get_config()
    params = query_data()
    params.setdefault("view", "open")
    q = services.search_items(params, config)
    items, pager = paginate(q, _int(params.get("page")))
    services.attach_deadlines(items, config)
    return render("items_list.html", items=items, pager=pager, params=params,
                  all_categories=list(Category.select().order_by(Category.sort_order)),
                  all_locations=list(Location.select().order_by(Location.sort_order)),
                  **_masters())


@app.get("/export.csv")
@login_required
def export_csv():
    config = services.get_config()
    q = services.search_items(query_data(), config)
    data = services.export_items_csv(q, config, include_contact=config.include_contact_in_csv and config.enable_contact_memo)
    services.log_audit(current_user(), "export_csv", "LostItem", summary="物品一覧CSV", req=request)
    fname = "lostitems_%s.csv" % datetime.date.today().strftime("%Y%m%d")
    return HTTPResponse(data.encode("utf-8"), **{
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": "attachment; filename=\"%s\"" % fname,
    })


@app.route("/items/new", method=["GET", "POST"])
@login_required
def item_new():
    config = services.get_config()
    errors, data = [], {"found_on": services.today().isoformat(), "found_time": services.now().strftime("%H:%M"),
                        "is_public": "auto", "finder_type": "staff"}
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        try:
            item = services.create_item(data, current_user(), config, req=request)
        except ValidationError as e:
            errors = e.errors
        else:
            photo_errors = []
            for upload in request.files.getall("photos")[:config.max_photos_per_item]:
                if upload and upload.filename:
                    try:
                        services.save_photo(item, upload, current_user(), config, req=request)
                    except ValidationError as e:
                        photo_errors.extend(e.errors)
            flash("「%s」を登録しました（管理番号 %s）。" % (item.title, item.control_no))
            for msg in sorted(set(photo_errors)):
                flash(msg, "warning")
            if data.get("after") == "label" and config.enable_print_views:
                redirect("/print/labels", ids=item.id)
            if data.get("after") == "new":
                redirect("/items/new")
            redirect("/items/%d" % item.id)
    return render("item_form.html", item=None, data=data, errors=errors, **_masters())


@app.get("/items/<item_id:int>")
@login_required
def item_detail(item_id):
    config = services.get_config()
    item = _get_item(item_id)
    item.dl = services.item_deadlines(item, config)
    audit = (AuditLog.select().where((AuditLog.target_type == "LostItem") & (AuditLog.target_id == str(item.id)))
             .order_by(AuditLog.created_at.desc()).limit(20))
    return render("item_detail.html", item=item, audit_logs=list(audit),
                  status_logs=list(item.status_logs.order_by(ItemStatusLog.changed_at.desc(), ItemStatusLog.id.desc())),
                  movement_logs=list(item.movement_logs),
                  actions=services.allowed_transitions(item, current_user(), config),
                  inquiry_matches=services.match_inquiries_for_item(item) if item.status in C.OPEN_STATUSES else [],
                  linked_inquiries=list(item.inquiries),
                  photos=list(item.photos), **_masters())


@app.route("/items/<item_id:int>/edit", method=["GET", "POST"])
@login_required
def item_edit(item_id):
    config = services.get_config()
    item = _get_item(item_id)
    errors = []
    data = {
        "found_on": item.found_on.isoformat(), "found_time": item.found_time or "", "title": item.title,
        "description": item.description or "", "category": str(item.category_id),
        "found_location": str(item.found_location_id), "found_location_detail": item.found_location_detail or "",
        "storage_location": str(item.storage_location_id),
        "cash_amount": "" if item.cash_amount is None else str(item.cash_amount),
        "is_valuable": "1" if item.is_valuable else "", "is_public": "1" if item.is_public else "0",
        "public_title": item.public_title or "", "finder_type": item.finder_type, "finder_rights": item.finder_rights,
        "note_internal": item.note_internal or "", "contact_memo": item.contact_memo or "",
    }
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        try:
            services.update_item(item, data, current_user(), config, req=request)
        except ValidationError as e:
            errors = e.errors
            item = _get_item(item_id)
        else:
            flash("変更を保存しました。")
            redirect("/items/%d" % item.id)
    m = _masters()
    # 無効化済みのマスタでも、現在の値は選択肢に残す
    for key, cur in (("categories", item.category), ("found_locations", item.found_location),
                     ("storage_locations", item.storage_location)):
        if cur not in m[key]:
            m[key].insert(0, cur)
    return render("item_form.html", item=item, data=data, errors=errors, **m)


@app.post("/items/<item_id:int>/status")
@login_required
def item_status(item_id):
    verify_csrf()
    config = services.get_config()
    item = _get_item(item_id)
    data = form_data()
    try:
        services.change_status(item, data.get("status"), current_user(), config, note=data.get("note"),
                               req=request, extra=data)
    except ValidationError as e:
        for msg in e.errors:
            flash(msg, "danger")
    else:
        flash("状態を「%s」に変更しました。" % C.STATUS[item.status]["label"])
    redirect("/items/%d" % item.id)


@app.route("/items/<item_id:int>/return", method=["GET", "POST"])
@login_required
def item_return(item_id):
    config = services.get_config()
    item = _get_item(item_id)
    errors = []
    data = {"returned_on": services.today().isoformat(), "returned_time": services.now().strftime("%H:%M")}
    if item.status not in C.OPEN_STATUSES:
        flash("この物品は既に処理済みです。", "warning")
        redirect("/items/%d" % item.id)
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        try:
            services.return_item(item, current_user(), data, req=request)
        except ValidationError as e:
            errors = e.errors
        else:
            flash("返却を登録しました。必要に応じて受領書を印刷し、受け取った方の署名をもらってください。")
            if data.get("print_receipt") and config.enable_print_views:
                redirect("/print/receipt/%d" % item.id)
            redirect("/items/%d" % item.id)
    return render("item_return.html", item=item, data=data, errors=errors)


@app.post("/items/<item_id:int>/delete")
@admin_required
def item_delete(item_id):
    verify_csrf()
    item = _get_item(item_id)
    title = item.title
    services.delete_item(item, current_user(), req=request)
    flash("「%s」を削除しました。" % title, "warning")
    redirect("/items")


@app.post("/items/<item_id:int>/photos")
@login_required
def item_photo_add(item_id):
    verify_csrf()
    config = services.get_config()
    item = _get_item(item_id)
    count = 0
    for upload in request.files.getall("photos"):
        if not upload or not upload.filename:
            continue
        try:
            services.save_photo(item, upload, current_user(), config, req=request)
            count += 1
        except ValidationError as e:
            for msg in e.errors:
                flash(msg, "danger")
            break
    if count:
        flash("写真を%d枚追加しました。" % count)
    redirect("/items/%d#photos" % item.id)


@app.post("/items/<item_id:int>/photos/<photo_id:int>/delete")
@login_required
def item_photo_delete(item_id, photo_id):
    verify_csrf()
    photo = ItemPhoto.get_or_none((ItemPhoto.id == photo_id) & (ItemPhoto.item == item_id))
    if photo is None:
        raise HTTPError(404)
    services.delete_photo(photo, current_user(), req=request)
    flash("写真を削除しました。")
    redirect("/items/%d#photos" % item_id)


@app.get("/photos/<photo_id:int>")
@login_required
def photo_file(photo_id):
    photo = ItemPhoto.get_or_none(ItemPhoto.id == photo_id)
    path = services.photo_path(photo) if photo else None
    if not path or not os.path.exists(path):
        raise HTTPError(404)
    resp = bottle.static_file(os.path.basename(path), root=os.path.dirname(path), mimetype=photo.content_type)
    resp.set_header("Cache-Control", "private, max-age=86400")
    return resp


@app.post("/items/bulk")
@login_required
def items_bulk():
    verify_csrf()
    config = services.get_config()
    data = form_data()
    ids = [int(i) for i in request.forms.getall("ids") if str(i).isdecimal()][:500]
    action = data.get("action")
    back = safe_local_path(data.get("back"), "/items")
    if not ids:
        flash("対象の物品を選択してください。", "warning")
        bottle.redirect(base_path() + back, 303)
    idstr = ",".join(str(i) for i in ids)
    if action == "labels":
        redirect("/print/labels", ids=idstr)
    if action == "police_list":
        redirect("/print/police", ids=idstr)
    items = list(LostItem.select().where(LostItem.id.in_(ids)))
    user = current_user()
    if action == "move":
        loc = Location.get_or_none((Location.id == _int(data.get("to_location"), 0)) & (Location.is_storage == True)  # noqa: E712
                                   & (Location.is_active == True))  # noqa: E712
        if not loc:
            flash("移動先を選択してください。", "warning")
        else:
            services.move_items(items, loc, user, note="一括移動", req=request)
            flash("%d件の保管場所を「%s」に変更しました。" % (len(items), loc.name))
    elif action in C.STATUS:
        ok, ng = 0, 0
        for item in items:
            try:
                services.change_status(item, action, user, config, note="一括操作", req=request)
                ok += 1
            except ValidationError:
                ng += 1
        flash("%d件を「%s」にしました。" % (ok, C.STATUS[action]["label"]))
        if ng:
            flash("%d件は権限または現在の状態により変更できませんでした。" % ng, "warning")
    bottle.redirect(base_path() + back, 303)


# ======================================================================
# 印刷・QR
# ======================================================================
def _print_enabled():
    if not services.get_config().enable_print_views:
        raise HTTPError(403, "印刷機能は無効になっています。")


def _ids_param():
    raw = request.query.get("ids", "")
    ids = [int(x) for x in raw.split(",") if x.strip().isdecimal()][:200]
    if not ids:
        raise HTTPError(404, "対象の物品が指定されていません。")
    return ids


@app.get("/print/item/<item_id:int>")
@login_required
def print_item(item_id):
    _print_enabled()
    config = services.get_config()
    item = _get_item(item_id)
    item.dl = services.item_deadlines(item, config)
    services.log_audit(current_user(), "print", "LostItem", item.id, "管理票", req=request)
    return render("print/item.html", item=item, status_logs=list(item.status_logs),
                  movement_logs=list(item.movement_logs), qr_url=external_url("/items/%d" % item.id))


@app.get("/print/labels")
@login_required
def print_labels():
    _print_enabled()
    config = services.get_config()
    ids = _ids_param()
    items = list(services.items_query().where(LostItem.id.in_(ids)).order_by(LostItem.id))
    layout = request.query.get("layout") or config.label_layout
    if layout not in LABEL_LAYOUTS:
        layout = "62x29"
    ids_str = ",".join(map(str, ids))
    services.log_audit(current_user(), "print", "LostItem", ids_str[:200], "ラベル %d件" % len(items), req=request)
    skip = min(max(_int(request.query.get("skip"), 0), 0), 11)
    return render("print/labels.html", items=items, layout=layout, skip=skip, ids_str=ids_str)


LABEL_LAYOUTS = ("62x29", "62x100", "a4-12")


@app.get("/print/receipt/<item_id:int>")
@login_required
def print_receipt(item_id):
    _print_enabled()
    item = _get_item(item_id)
    services.log_audit(current_user(), "print", "LostItem", item.id, "受領書", req=request)
    return render("print/receipt.html", item=item)


@app.get("/print/police")
@login_required
def print_police():
    _print_enabled()
    config = services.get_config()
    ids = _ids_param()
    items = services.attach_deadlines(services.items_query().where(LostItem.id.in_(ids))
                                      .order_by(LostItem.found_on, LostItem.id), config)
    services.log_audit(current_user(), "print", "LostItem", None, "警察提出用一覧 %d件" % len(items), req=request)
    return render("print/police.html", items=items)


@app.get("/print/poster")
@login_required
def print_poster():
    _print_enabled()
    return render("print/poster.html", public_url=external_url("/public"))


@app.get("/qr/item/<item_id:int>.svg")
@login_required
def qr_item(item_id):
    if not services.get_config().enable_qr:
        raise HTTPError(404)
    return HTTPResponse(services.qr_svg(external_url("/items/%d" % item_id)), **{
        "Content-Type": "image/svg+xml", "Cache-Control": "private, max-age=86400"})


@app.get("/qr/public.svg")
@login_required
def qr_public():
    # Host ヘッダ由来の URL を共有キャッシュに載せないよう、ログイン必須・private にする
    return HTTPResponse(services.qr_svg(external_url("/public")), **{
        "Content-Type": "image/svg+xml", "Cache-Control": "private, max-age=3600"})


# ======================================================================
# 問い合わせ（探し物の届出）
# ======================================================================
@app.get("/inquiries")
@login_required
def inquiries_list():
    params = query_data()
    view = params.get("view") or "open"
    q = Inquiry.select().order_by(Inquiry.created_at.desc())
    if view == "open":
        q = q.where(Inquiry.status.in_(["new", "searching", "found"]))
    elif view in C.INQUIRY_STATUS:
        q = q.where(Inquiry.status == view)
    rows, pager = paginate(q, _int(params.get("page")))
    return render("inquiries_list.html", inquiries=rows, pager=pager, params=params, view=view)


@app.route("/inquiries/new", method=["GET", "POST"])
@login_required
def inquiry_new():
    errors, data = [], {"channel": "phone"}
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        try:
            inq = services.create_inquiry(data, data.get("channel") or "phone", current_user(), req=request)
        except ValidationError as e:
            errors = e.errors
        else:
            flash("問い合わせを登録しました。候補の物品を確認してください。")
            redirect("/inquiries/%d" % inq.id)
    return render("inquiry_form.html", data=data, errors=errors, **_masters())


@app.route("/inquiries/<inq_id:int>", method=["GET", "POST"])
@login_required
def inquiry_detail(inq_id):
    inq = Inquiry.get_or_none(Inquiry.id == inq_id)
    if inq is None:
        raise HTTPError(404, "問い合わせが見つかりません。")
    if request.method == "POST":
        verify_csrf()
        services.update_inquiry(inq, form_data(), current_user(), req=request)
        flash("問い合わせを更新しました。")
        redirect("/inquiries/%d" % inq.id)
    config = services.get_config()
    matches = services.match_items_for_inquiry(inq) if inq.status != "closed" else []
    for _, item, _ in matches:
        item.dl = services.item_deadlines(item, config)
    return render("inquiry_detail.html", inq=inq, matches=matches)


# ======================================================================
# 公開ページ（ログイン不要）
# ======================================================================
def _public_enabled():
    config = services.get_config()
    if not config.public_enabled:
        raise HTTPError(404, "このページは公開されていません。")
    return config


@app.get("/public")
def public_list():
    config = _public_enabled()
    params = query_data()
    items, pager = paginate(services.public_items(config, params), _int(params.get("page")), per_page=60)
    cats = list(Category.select().where((Category.is_active == True) & (Category.is_public == True)).order_by(Category.sort_order))  # noqa: E712
    return render("public/list.html", items=items, pager=pager, params=params, categories=cats)


@app.route("/public/inquiry", method=["GET", "POST"])
def public_inquiry():
    config = _public_enabled()
    if not config.public_inquiry_enabled:
        raise HTTPError(404)
    errors, data = [], {}
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        stamp = security.unsign(data.get("form_stamp"), "form") or {}
        recent = Inquiry.select().where((Inquiry.ip_addr == request.remote_addr) & (
            Inquiry.created_at >= services.now() - datetime.timedelta(hours=1))).count()
        if data.get("website"):  # ハニーポット（ボット対策）
            redirect("/public/thanks")
        if time.time() - stamp.get("t", 0) < 3:
            errors.append("送信が早すぎます。内容を確認して、もう一度送信してください。")
        elif recent >= 5:
            errors.append("短時間に多数の送信がありました。時間をおいてお試しいただくか、窓口までお問い合わせください。")
        elif not data.get("agree"):
            errors.append("個人情報の取り扱いに同意してください。")
        if not errors:
            try:
                inq = services.create_inquiry(data, "web", None, req=request)
            except ValidationError as e:
                errors = e.errors
            else:
                # 外部から送られた Host ヘッダで偽のリンクを作られないよう、URL は public_url 設定時のみ入れる
                where = ("確認: %s/inquiries/%d" % (settings.public_url, inq.id) if settings.public_url
                         else "管理画面の「問い合わせ」で #%d を確認してください。" % inq.id)
                services.send_mail("[%s] 落とし物の問い合わせがありました" % (config.facility_name or APP_NAME),
                                   "公開ページから新しい問い合わせが届きました。\n\n特徴: %s\n\n%s\n"
                                   % (inq.description, where))
                redirect("/public/thanks")
    cats = list(Category.select().where(Category.is_active == True).order_by(Category.sort_order))  # noqa: E712
    return render("public/inquiry.html", data=data, errors=errors, categories=cats,
                  form_stamp=security.sign({"t": time.time()}, "form"))


@app.get("/public/thanks")
def public_thanks():
    _public_enabled()
    return render("public/thanks.html")


# ======================================================================
# 統計
# ======================================================================
@app.get("/stats")
@login_required
def stats_page():
    return render("stats.html", s=services.stats(12))


# ======================================================================
# アカウント
# ======================================================================
@app.route("/account", method=["GET", "POST"])
@login_required
def account():
    user = current_user()
    errors = []
    if request.method == "POST":
        verify_csrf()
        if settings.demo_mode:
            errors.append("デモ環境ではパスワードを変更できません。")
        else:
            data = form_data()
            if not security.verify_password(data.get("current_password"), user.password_hash):
                errors.append("現在のパスワードが正しくありません。")
            prob = security.password_problems(data.get("new_password"))
            if prob:
                errors.append(prob)
            if data.get("new_password") != data.get("new_password_confirm"):
                errors.append("確認用パスワードが一致しません。")
            if not errors:
                user.password_hash = security.hash_password(data["new_password"])
                user.session_version += 1
                user.save()
                login_user(user)
                services.log_audit(user, "change_password", "User", user.id, req=request)
                flash("パスワードを変更しました。")
                redirect("/account")
    return render("account.html", errors=errors)


# ======================================================================
# 管理: 設定・マスタ・ユーザー・監査ログ
# ======================================================================
CONFIG_BOOLS = ["police_deadline_enabled", "enable_approval_for_disposal", "enable_approval_for_police",
                "enable_contact_memo", "include_contact_in_csv", "enable_photos", "enable_print_views", "enable_qr",
                "public_enabled", "public_show_location", "public_inquiry_enabled"]
CONFIG_INTS = {"default_retention_days": (1, 3650), "alert_before_days": (0, 365), "police_deadline_days": (1, 365),
               "max_photos_per_item": (0, 30), "photo_max_px": (400, 4000), "public_days": (1, 3650),
               "inquiry_contact_retention_days": (0, 3650), "purge_closed_after_days": (0, 36500)}
CONFIG_TEXTS = ["facility_name", "ui_notice_text", "control_no_prefix", "print_header_text", "label_layout",
                "public_intro", "public_contact_text"]


@app.route("/settings", method=["GET", "POST"])
@admin_required
def settings_page():
    config = services.get_config()
    errors = []
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        tab = data.get("tab") or "basic"
        for key in CONFIG_TEXTS:
            if key in data:
                setattr(config, key, (data.get(key) or "").strip()[:2000])
        for key, (lo, hi) in CONFIG_INTS.items():
            if key in data:
                val = services.parse_int(data.get(key), key, errors, minimum=lo, maximum=hi)
                if val is not None:
                    setattr(config, key, val)
        for key in CONFIG_BOOLS:
            if ("has_" + key) in data:
                setattr(config, key, bool(data.get(key)))
        if errors:
            errors = ["入力値に誤りがあります（数値の範囲を確認してください）。"]
        else:
            config.save()
            services.log_audit(current_user(), "update_settings", "AppConfig", config.id, tab, req=request)
            flash("設定を保存しました。")
            redirect("/settings", tab=tab)
    return render("settings.html", errors=errors, tab=request.query.get("tab", "basic"))


@app.route("/settings/categories", method=["GET", "POST"])
@admin_required
def categories_page():
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        errs = []
        action = data.get("action")
        name = (data.get("name") or "").strip()[:50]
        if action in ("add", "update") and not name:
            flash("名称を入力してください。", "danger")
            redirect("/settings/categories")
        retention = services.parse_int(data.get("retention_days"), "保管日数", errs, minimum=1, maximum=3650)
        fields = dict(name=name, retention_days=retention, is_valuable=bool(data.get("is_valuable")),
                      is_public=bool(data.get("is_public")), police_required=bool(data.get("police_required")),
                      sort_order=services.parse_int(data.get("sort_order"), "並び順", errs) or 0)
        if action == "add":
            cat = Category.create(**fields)
            summary = "追加: %s" % cat.name
        else:
            cat = Category.get_or_none(Category.id == _int(data.get("id"), 0))
            if cat is None:
                raise HTTPError(404)
            if action == "toggle":
                cat.is_active = not cat.is_active
                summary = "%s: %s" % ("有効化" if cat.is_active else "無効化", cat.name)
            else:
                for k, v in fields.items():
                    setattr(cat, k, v)
                summary = "更新: %s" % cat.name
            cat.save()
        services.log_audit(current_user(), "manage_master", "Category", cat.id, summary, req=request)
        flash("カテゴリを保存しました。")
        redirect("/settings/categories")
    cats = list(Category.select().order_by(Category.sort_order, Category.id))
    return render("categories.html", categories=cats)


@app.route("/settings/locations", method=["GET", "POST"])
@admin_required
def locations_page():
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        errs = []
        action = data.get("action")
        name = (data.get("name") or "").strip()[:50]
        if action in ("add", "update") and not name:
            flash("名称を入力してください。", "danger")
            redirect("/settings/locations")
        fields = dict(name=name, is_found=bool(data.get("is_found")), is_storage=bool(data.get("is_storage")),
                      sort_order=services.parse_int(data.get("sort_order"), "並び順", errs) or 0)
        if action in ("add", "update") and not (fields["is_found"] or fields["is_storage"]):
            flash("「発見場所」「保管場所」の少なくとも一方にチェックしてください。", "danger")
            redirect("/settings/locations")
        if action == "add":
            loc = Location.create(**fields)
            summary = "追加: %s" % loc.name
        else:
            loc = Location.get_or_none(Location.id == _int(data.get("id"), 0))
            if loc is None:
                raise HTTPError(404)
            if action == "toggle":
                loc.is_active = not loc.is_active
                summary = "%s: %s" % ("有効化" if loc.is_active else "無効化", loc.name)
            else:
                for k, v in fields.items():
                    setattr(loc, k, v)
                summary = "更新: %s" % loc.name
            loc.save()
        services.log_audit(current_user(), "manage_master", "Location", loc.id, summary, req=request)
        flash("場所を保存しました。")
        redirect("/settings/locations")
    locs = list(Location.select().order_by(Location.sort_order, Location.id))
    return render("locations.html", locations=locs)


@app.route("/settings/users", method=["GET", "POST"])
@admin_required
def users_page():
    me = current_user()
    if request.method == "POST":
        verify_csrf()
        data = form_data()
        action = data.get("action")
        if action == "add":
            username = (data.get("username") or "").strip()[:50]
            pw = data.get("password") or ""
            prob = security.password_problems(pw)
            if not username:
                flash("ユーザー名を入力してください。", "danger")
            elif User.select().where(User.username == username).exists():
                flash("このユーザー名は既に使われています。", "danger")
            elif prob:
                flash(prob, "danger")
            else:
                u = User.create(username=username, display_name=(data.get("display_name") or "").strip()[:50],
                                role=data.get("role") if data.get("role") in C.ROLES else "staff",
                                password_hash=security.hash_password(pw))
                services.log_audit(me, "manage_user", "User", u.id, "追加: %s (%s)" % (u.username, C.ROLES[u.role]), req=request)
                flash("ユーザー「%s」を追加しました。" % u.username)
        else:
            u = User.get_or_none(User.id == _int(data.get("id"), 0))
            if u is None:
                raise HTTPError(404)
            if settings.demo_mode and action in ("password", "toggle", "update"):
                flash("デモ環境では既存ユーザーを変更できません（追加は可能です）。", "warning")
                redirect("/settings/users")
            if action == "update":
                new_role = data.get("role") if data.get("role") in C.ROLES else u.role
                if u.id == me.id and new_role != "admin":
                    flash("自分自身の管理者権限は外せません。", "danger")
                    redirect("/settings/users")
                u.role = new_role
                u.display_name = (data.get("display_name") or "").strip()[:50]
                u.save()
                services.log_audit(me, "manage_user", "User", u.id, "更新: %s (%s)" % (u.username, C.ROLES[u.role]), req=request)
                flash("ユーザー「%s」を更新しました。" % u.username)
            elif action == "toggle":
                if u.id == me.id:
                    flash("自分自身は無効にできません。", "danger")
                else:
                    u.is_active = not u.is_active
                    u.session_version += 1
                    u.save()
                    services.log_audit(me, "manage_user", "User", u.id, "%s: %s" % ("有効化" if u.is_active else "無効化", u.username), req=request)
                    flash("ユーザー「%s」を%sにしました。" % (u.username, "有効" if u.is_active else "無効"))
            elif action == "password":
                pw = data.get("password") or ""
                prob = security.password_problems(pw)
                if prob:
                    flash(prob, "danger")
                else:
                    u.password_hash = security.hash_password(pw)
                    u.session_version += 1
                    u.save()
                    services.log_audit(me, "manage_user", "User", u.id, "パスワード再設定: %s" % u.username, req=request)
                    flash("「%s」のパスワードを再設定しました。" % u.username)
        redirect("/settings/users")
    users = list(User.select().order_by(User.is_active.desc(), User.id))
    return render("users.html", users=users)


def _audit_query(params):
    q = AuditLog.select().order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    if params.get("actor", "").isdigit():
        q = q.where(AuditLog.actor == int(params["actor"]))
    if params.get("action"):
        q = q.where(AuditLog.action == params["action"])
    errs = []
    d1 = services.parse_date(params.get("date_from"), "開始日", errs)
    d2 = services.parse_date(params.get("date_to"), "終了日", errs)
    if d1:
        q = q.where(AuditLog.created_at >= datetime.datetime.combine(d1, datetime.time()))
    if d2:
        q = q.where(AuditLog.created_at < datetime.datetime.combine(d2 + datetime.timedelta(days=1), datetime.time()))
    if params.get("q"):
        q = q.where(AuditLog.summary ** ("%%%s%%" % params["q"]))
    return q


@app.get("/audit")
@admin_required
def audit_page():
    params = query_data()
    logs, pager = paginate(_audit_query(params), _int(params.get("page")))
    return render("audit.html", logs=logs, pager=pager, params=params, users=list(User.select().order_by(User.username)))


@app.get("/audit/export.csv")
@admin_required
def audit_csv():
    data = services.export_audit_csv(_audit_query(query_data()))
    services.log_audit(current_user(), "export_csv", "AuditLog", summary="監査ログCSV", req=request)
    return HTTPResponse(data.encode("utf-8"), **{
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": "attachment; filename=\"audit_%s.csv\"" % datetime.date.today().strftime("%Y%m%d")})


@app.get("/settings/maintenance")
@admin_required
def maintenance_page():
    size = os.path.getsize(settings.db_path) if os.path.exists(settings.db_path) else 0
    photos = ItemPhoto.select().count()
    return render("maintenance.html", db_size=size, photo_count=photos)


@app.get("/settings/backup.db")
@admin_required
def backup_download():
    demo_guard("デモ環境ではバックアップをダウンロードできません。")
    path = services.backup_database()
    try:
        with open(path, "rb") as f:
            body = f.read()
    finally:
        os.remove(path)
    services.log_audit(current_user(), "backup", summary="データベースのバックアップをダウンロード", req=request)
    return HTTPResponse(body, **{
        "Content-Type": "application/octet-stream",
        "Content-Disposition": "attachment; filename=\"lostitemboard_%s.db\"" % datetime.datetime.now().strftime("%Y%m%d_%H%M")})


@app.post("/settings/purge")
@admin_required
def purge_now():
    verify_csrf()
    res = services.purge_expired(services.get_config(), force=True)
    flash("保持期限を過ぎた問い合わせ連絡先 %d件、物品の連絡先メモ %d件、写真 %d枚を削除しました。" % (res["inquiries"], res["contact_memos"], res["photos"]))
    redirect("/settings/maintenance")


