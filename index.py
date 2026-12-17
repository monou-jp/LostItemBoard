#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""LostItemBoard エントリポイント

- Apache などの CGI として設置する場合: このファイルに実行権限 (755) を付ける
  1行目の Python のパスはサーバーに合わせて変更してください
  （例: Xserver なら #!/usr/bin/python3.11 など）
- 開発時に手元で起動する場合: python index.py --dev  （または python run.py）
- WSGI サーバーで動かす場合は wsgi.py を使ってください
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    if "--dev" in sys.argv:
        from run import main
        main()
    else:
        try:
            from lostitemboard.web import app
            import bottle
            bottle.run(app, server="cgi", quiet=True)
        except Exception:  # 起動前のエラー（ライブラリ不足など）を画面に出す
            import traceback
            sys.stdout.write("Status: 500 Internal Server Error\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n")
            sys.stdout.write("LostItemBoard の起動に失敗しました。README の「CGIで設置する」を確認してください。\n\n")
            if os.environ.get("LIB_DEBUG", "").lower() in ("1", "true"):
                traceback.print_exc(file=sys.stdout)
            else:
                sys.stdout.write("%s\n" % sys.exc_info()[1])
