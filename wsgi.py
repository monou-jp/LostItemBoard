# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp) and LostItemBoard contributors
"""WSGI エントリポイント

例:
  waitress-serve --listen=0.0.0.0:8088 wsgi:application
  gunicorn -w 2 -b 0.0.0.0:8088 wsgi:application   (Linux)
  Apache mod_wsgi: WSGIScriptAlias /lost /path/to/LostItemBoard-OSS/wsgi.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lostitemboard.web import app as application  # noqa: E402
