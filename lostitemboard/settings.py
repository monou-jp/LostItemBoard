# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""実行環境の設定を読み込む。

優先順位: 環境変数 (LIB_*) > config.ini > 既定値

config.ini はアプリのルート（index.py と同じ場所）に置く。
環境変数 LIB_CONFIG でファイルの場所を変更できる。
"""
import configparser
import os
import secrets

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_DIR = os.path.join(ROOT_DIR, "templates")
STATIC_DIR = os.path.join(ROOT_DIR, "static")
DEFAULT_SOURCE_URL = "https://github.com/monou-jp/LostItemBoard"


def _truthy(value):
    return str(value).strip().lower() in ("1", "true", "yes", "on")


class Settings:
    """起動時に一度だけ読み込む設定値。画面から変更する運用設定は models.AppConfig 側。"""

    def __init__(self, config_path=None):
        self.config_path = config_path or os.environ.get(
            "LIB_CONFIG", os.path.join(ROOT_DIR, "config.ini")
        )
        cp = configparser.ConfigParser()
        if os.path.exists(self.config_path):
            cp.read(self.config_path, encoding="utf-8")
        self._cp = cp

        self.data_dir = self._abs(self.get("app", "data_dir", "data"))
        self.db_path = self._abs(self.get("app", "db_path", os.path.join(self.data_dir, "lostitemboard.db")))
        self.upload_dir = self._abs(self.get("app", "upload_dir", os.path.join(self.data_dir, "uploads")))
        self.debug = _truthy(self.get("app", "debug", "false"))
        # base_path: URLの先頭パス。空なら自動判定（通常は空でOK）
        self.base_path = self.get("app", "base_path", "").rstrip("/")
        # QRコードや通知メールに使う外部URL（例: https://lost.example.jp）。空なら自動判定
        self.public_url = self.get("app", "public_url", "").rstrip("/")
        self.sqlite_journal_mode = self.get("app", "sqlite_journal_mode", "delete")
        # AGPL 第13条: 利用者にソースコードの入手先を示す（改変版を公開運用する場合は自分のリポジトリに変更）
        self.source_url = self.get("app", "source_url", DEFAULT_SOURCE_URL).strip()
        # 1リクエストの本文の上限（写真アップロードを含む）。超えると 413
        self.max_request_mb = int(self.get("app", "max_request_mb", "100"))

        self.secret_key = self.get("security", "secret_key", "") or self._load_or_create_secret()
        self.session_hours = int(self.get("security", "session_hours", "12"))
        # true: 常に Secure 属性を付ける / false: HTTPS でアクセスされたときだけ自動で付ける
        self.cookie_secure = _truthy(self.get("security", "cookie_secure", "false"))
        # リバースプロキシ配下のときだけ true。X-Forwarded-For / -Proto / -Host を信用する
        self.trust_proxy_headers = _truthy(self.get("security", "trust_proxy_headers", "false"))
        # 設定すると、初期設定画面（最初の管理者作成）でこのキーの入力を求める。インターネットに公開する場合に推奨
        self.setup_token = self.get("security", "setup_token", "").strip()
        self.login_max_failures = int(self.get("security", "login_max_failures", "5"))
        self.login_lock_minutes = int(self.get("security", "login_lock_minutes", "15"))

        self.demo_mode = _truthy(self.get("demo", "enabled", "false"))
        self.demo_reset_hours = float(self.get("demo", "reset_hours", "3"))
        self.demo_info_url = self.get("demo", "info_url", "https://monou.jp/")

        self.mail_enabled = _truthy(self.get("mail", "enabled", "false"))
        self.mail_host = self.get("mail", "host", "localhost")
        self.mail_port = int(self.get("mail", "port", "25"))
        self.mail_user = self.get("mail", "user", "")
        self.mail_password = self.get("mail", "password", "")
        self.mail_tls = self.get("mail", "tls", "none")  # none / starttls / ssl
        self.mail_from = self.get("mail", "from", "")
        self.mail_to = self.get("mail", "to", "")

    # -- helpers -------------------------------------------------------
    def get(self, section, key, default=""):
        env_key = "LIB_%s_%s" % (section.upper(), key.upper())
        if env_key in os.environ:
            return os.environ[env_key]
        # 互換用の短い環境変数
        short = {"secret_key": "LIB_SECRET_KEY", "debug": "LIB_DEBUG"}.get(key)
        if short and short in os.environ:
            return os.environ[short]
        if section == "demo" and key == "enabled" and "LIB_DEMO_MODE" in os.environ:
            return os.environ["LIB_DEMO_MODE"]
        return self._cp.get(section, key, fallback=default)

    def _abs(self, path):
        return path if os.path.isabs(path) else os.path.join(ROOT_DIR, path)

    def _load_or_create_secret(self):
        """secret_key 未設定なら data/secret.key を自動生成して使う。"""
        os.makedirs(self.data_dir, exist_ok=True)
        path = os.path.join(self.data_dir, "secret.key")
        if os.path.exists(path):
            with open(path, "r", encoding="ascii") as f:
                key = f.read().strip()
                if key:
                    return key
        key = secrets.token_hex(32)
        try:
            with open(path, "w", encoding="ascii") as f:
                f.write(key)
            os.chmod(path, 0o600)
        except OSError:
            pass
        return key


settings = Settings()


def reload_settings(config_path=None):
    """テスト用: 設定を読み直す"""
    settings.__init__(config_path)
    return settings
