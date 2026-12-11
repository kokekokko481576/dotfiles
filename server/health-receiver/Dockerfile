# wysie/health-connect-webhook-receiver (MIT, commit 8955581) をvendoringしたもの。
# 変更点は src/hcwebhook_receiver/server.py の "LOCAL PATCH" コメント箇所のみ。
FROM python:3.12-slim

RUN useradd -u 1000 -m app
WORKDIR /app
COPY pyproject.toml LICENSE ./
COPY src ./src
# pyproject の readme 参照を満たすためのダミー
RUN touch README.md && pip install --no-cache-dir .

ENV HCWEBHOOK_HOST=0.0.0.0 \
    HCWEBHOOK_PORT=8787 \
    HCWEBHOOK_DB=/data/health_connect.sqlite \
    HCWEBHOOK_LOG=/dev/stdout \
    PYTHONUNBUFFERED=1

USER app
VOLUME ["/data"]
EXPOSE 8787
CMD ["hcwebhook-receiver"]
