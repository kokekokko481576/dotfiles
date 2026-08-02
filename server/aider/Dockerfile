# aider-chat用の実行環境。母艦のシステムPython(3.14)が新しすぎて
# aider-chatの依存(numpy等)がwheelビルドに失敗するため、Python 3.12の
# コンテナに隔離する(guide/24_aider設定.md参照)。
FROM python:3.12-slim

RUN pip install --no-cache-dir aider-chat && \
    apt-get update && apt-get install -y --no-install-recommends git && \
    rm -rf /var/lib/apt/lists/* && \
    git config --global --add safe.directory '*' && \
    git config --global include.path /root/.gitconfig-host

WORKDIR /workspace
ENTRYPOINT ["aider"]
