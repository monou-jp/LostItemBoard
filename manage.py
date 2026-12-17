# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""管理用コマンド

  python manage.py init                       DB を作成（通常は初回アクセス時に自動作成）
  python manage.py create-admin USER          管理者ユーザーを作成（パスワードは対話入力）
  python manage.py reset-password USER        パスワードを再設定（ログインロックも解除）
  python manage.py unlock USER                ログイン失敗によるロックを解除
  python manage.py demo                       DB を消してデモ用サンプルデータで作り直す
  python manage.py purge                      保持期限切れの個人情報・写真を削除（cron 向け）
  python manage.py backup [保存先]            DB のバックアップを作成
  python manage.py version                    バージョンを表示
"""
import datetime
import getpass
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lostitemboard import __version__, demo, security, services  # noqa: E402
from lostitemboard.models import User  # noqa: E402
from lostitemboard.settings import settings  # noqa: E402
from lostitemboard.web import init_database  # noqa: E402


def _ask_password():
    while True:
        pw = getpass.getpass("パスワード: ")
        prob = security.password_problems(pw)
        if prob:
            print(prob)
            continue
        if pw != getpass.getpass("パスワード（確認）: "):
            print("一致しません。")
            continue
        return pw


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd = argv[1]
    if cmd == "version":
        print("LostItemBoard %s" % __version__)
        return 0
    if cmd == "demo":
        demo.rebuild()
        print("デモデータを作成しました: %s" % settings.db_path)
        for u, pw, role, _ in demo.DEMO_USERS:
            print("  %-9s / %s" % (u, pw))
        return 0
    init_database()
    if cmd == "init":
        print("DB を初期化しました: %s" % settings.db_path)
    elif cmd == "create-admin":
        name = argv[2] if len(argv) > 2 else input("ユーザー名: ").strip()
        if User.select().where(User.username == name).exists():
            print("既に存在します。")
            return 1
        User.create(username=name, password_hash=security.hash_password(_ask_password()), role="admin")
        print("管理者 %s を作成しました。" % name)
    elif cmd == "reset-password":
        name = argv[2] if len(argv) > 2 else input("ユーザー名: ").strip()
        user = User.get_or_none(User.username == name)
        if not user:
            print("ユーザーが見つかりません。")
            return 1
        user.password_hash = security.hash_password(_ask_password())
        user.session_version += 1
        user.is_active = True
        user.save()
        security.clear_failures(name)
        print("パスワードを再設定しました。")
    elif cmd == "unlock":
        name = argv[2] if len(argv) > 2 else input("ユーザー名: ").strip()
        n = security.clear_failures(name)
        print("ロックを解除しました（失敗記録 %d件を削除）。" % n)
    elif cmd == "purge":
        res = services.purge_expired(services.get_config(), force=True)
        print("問い合わせ連絡先 %d件 / 物品の連絡先メモ %d件 / 写真 %d枚 を削除しました。" % (res["inquiries"], res["contact_memos"], res["photos"]))
    elif cmd == "backup":
        dest_dir = argv[2] if len(argv) > 2 else os.path.join(settings.data_dir, "backup")
        os.makedirs(dest_dir, exist_ok=True)
        tmp = services.backup_database()
        dest = os.path.join(dest_dir, "lostitemboard_%s.db" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        shutil.move(tmp, dest)
        print("バックアップを作成しました: %s" % dest)
        print("写真は %s をあわせてコピーしてください。" % settings.upload_dir)
    else:
        print("不明なコマンドです: %s" % cmd)
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
