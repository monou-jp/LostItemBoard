# SPDX-License-Identifier: AGPL-3.0-or-later
# LostItemBoard を手軽に試す・小規模運用するためのコンテナ
#   docker compose up -d   → http://localhost:8088/
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LIB_APP_DATA_DIR=/data

# 期限計算はサーバーの現地時刻で行うため、TZ（compose.yaml）を効かせる tzdata を入れる
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt waitress

COPY . .
RUN useradd --system --uid 10001 --home-dir /app lib \
    && mkdir -p /data && chown lib /data
USER lib

VOLUME ["/data"]
EXPOSE 8088
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8088/api/health', timeout=4)"
CMD ["waitress-serve", "--listen=0.0.0.0:8088", "--threads=4", "wsgi:application"]
