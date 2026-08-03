"""
OpenWebUIの「External Web Search」エンジン向けブリッジ。

OpenWebUIはWeb Search機能で外部エンジンとして使うと、以下の契約でPOSTしてくる:
  POST {query, count} / Authorization: Bearer <token>
  -> [{"link":..., "title":..., "snippet":...}, ...]

内部的にはweb_tools.web_search_structured()(Vertex AI Geminiの
「Grounding with Google Search」)を叩くだけ。Google Custom Search JSON API
(GOOGLE_CSE_API_KEY/GOOGLE_CSE_ID)はプロジェクト側で403のまま解消していないため
使わず、既に動作実績のあるGemini grounding経路を使い回す。詳細: web_tools.py参照。

qwen2.5:7b(Qwen2.5:7B-ollama-thirdwave)はtool-calling自体が弱く自律的な検索判断はさせていない
(litellm/strip_tools_ollama_gpu.pyでtools系パラメータを常時除去)。この代わりに
OpenWebUIのWeb Search機能(ユーザーがメッセージ入力欄でトグルする方式。モデルの
tool-calling能力に依存せず、検索結果を素の文脈として注入する)経由でどのモデルにも
使えるようにする。
"""
import os
import logging

from aiohttp import web

from web_tools import web_search_structured

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

_TOKEN = os.environ.get("SEARCH_BRIDGE_TOKEN", "")
_PORT = int(os.environ.get("SEARCH_BRIDGE_PORT", "8090"))


def _authorized(request: web.Request) -> bool:
    if not _TOKEN:
        return False
    return request.headers.get("Authorization") == f"Bearer {_TOKEN}"


async def handle_search(request: web.Request) -> web.Response:
    if not _authorized(request):
        return web.json_response({"error": "unauthorized"}, status=401)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "invalid json body"}, status=400)

    query = (body.get("query") or "").strip()
    if not query:
        return web.json_response({"error": "query is required"}, status=400)
    count = int(body.get("count") or 5)

    results = await web_search_structured(query, num_results=count)
    return web.json_response(results)


def build_app() -> web.Application:
    app = web.Application()
    app.router.add_post("/search", handle_search)
    return app


if __name__ == "__main__":
    if not _TOKEN:
        log.warning("SEARCH_BRIDGE_TOKEN未設定です。全リクエストが401になります。")
    web.run_app(build_app(), host="0.0.0.0", port=_PORT)
