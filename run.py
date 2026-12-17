# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""開発・小規模運用向けの簡易サーバー

  python run.py                 # http://localhost:8088
  python run.py --host 0.0.0.0 --port 8080
  python run.py --server waitress   # waitress がインストールされていれば本番運用にも使える
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    parser = argparse.ArgumentParser(description="LostItemBoard server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--server", default="wsgiref", help="wsgiref / waitress など bottle が対応するサーバー")
    parser.add_argument("--dev", action="store_true", help="自動リロード・デバッグ表示")
    args, _ = parser.parse_known_args()
    import bottle
    from lostitemboard.web import app
    from lostitemboard.settings import settings
    debug = args.dev or settings.debug
    bottle.debug(debug)
    print("LostItemBoard: http://%s:%d/  (Ctrl+C で終了)" % (args.host, args.port))
    bottle.run(app, host=args.host, port=args.port, server=args.server, reloader=args.dev, quiet=not debug)


if __name__ == "__main__":
    main()
