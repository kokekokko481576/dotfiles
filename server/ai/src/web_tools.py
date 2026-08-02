"""
Web閲覧ツール(検索・URL取得)。

run_shell/read_file等と違い、ホスト実行エージェント(Unixソケット)は経由しない。
外部インターネットへのHTTPリクエストであり、ホスト側のシェル・ファイルアクセスとは
異なる権限を必要としないため、Botコンテナ自身が直接行う。

検索はVertex AI Geminiの「Grounding with Google Search」を使う。既存のLiteLLM経由で
`tools=[{"googleSearch": {}}]`を渡すだけで動き、追加のAPIキーは不要。
変遷: DuckDuckGoスクレイピング(サーバーIPがbot対策で常時ブロック) → Google Custom
Search JSON API(キー・API有効化・billing全て設定済みでも403が解消せず断念) → 現方式。
検索専用の別リクエストとしてgroundingを使うため、エージェント本体のfunction calling
(googleSearchとfunctionDeclarationsは同一リクエストで併用不可)とは干渉しない。
"""
import os
import asyncio
import ipaddress
import logging
from html.parser import HTMLParser
from urllib.parse import urlparse

import aiohttp
from yarl import URL
from openai import AsyncOpenAI

log = logging.getLogger(__name__)

# fetch_urlのSSRF対策。web_search/fetch_urlの結果はプロンプトインジェクション経由で
# 「このURLも見てきて」と誘導されうる外部由来の指示になりうるため、内部専用サービス
# (litellm/ollama/tailscale上のGPU推論ノード等)への到達を確実に遮断する。
# ホスト名ベースの許可リストではなく解決後のIPで判定することで、Dockerの内部DNS名
# (litellm, wani等)経由の迂回も防ぐ。
_BLOCKED_NETWORKS = [
    ipaddress.ip_network("127.0.0.0/8"),      # loopback
    ipaddress.ip_network("10.0.0.0/8"),       # RFC1918
    ipaddress.ip_network("172.16.0.0/12"),    # RFC1918(dockerブリッジ含む)
    ipaddress.ip_network("192.168.0.0/16"),   # RFC1918
    ipaddress.ip_network("169.254.0.0/16"),   # link-local
    ipaddress.ip_network("100.64.0.0/10"),    # Tailscale CGNAT
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]


async def _resolve_is_blocked(hostname: str) -> bool:
    """hostnameを解決し、内部/プライベートIPに解決されるなら真を返す。"""
    try:
        infos = await asyncio.get_event_loop().getaddrinfo(hostname, None)
    except Exception:
        return True  # 解決できないホストは安全側に倒して拒否
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if any(ip in net for net in _BLOCKED_NETWORKS):
            return True
    return False

_UA = "Mozilla/5.0 (compatible; ButlerBot/1.0)"
_TIMEOUT = aiohttp.ClientTimeout(total=15)

_LITELLM_BASE_URL = os.environ.get("LITELLM_BASE_URL", "http://litellm:4000/v1")
_LITELLM_MASTER_KEY = os.environ.get("LITELLM_MASTER_KEY", "")
_SEARCH_MODEL = os.environ.get("WEB_SEARCH_MODEL", "gemini-2.5-flash-vertex")

_llm = AsyncOpenAI(base_url=_LITELLM_BASE_URL, api_key=_LITELLM_MASTER_KEY)


class _TextExtractor(HTMLParser):
    """<script>/<style>を除いた本文テキストだけを抽出する。"""

    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0:
            text = data.strip()
            if text:
                self.chunks.append(text)

    def get_text(self) -> str:
        return "\n".join(self.chunks)


def _html_to_text(html: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:
        pass
    return parser.get_text()


async def _grounded_search(query: str, prompt: str):
    """Gemini(Google Search grounding)を1回叩き、(応答文, groundingChunks)を返す。"""
    response = await _llm.chat.completions.create(
        model=_SEARCH_MODEL,
        messages=[{"role": "user", "content": prompt}],
        tools=[{"googleSearch": {}}],
    )
    answer = response.choices[0].message.content or ""
    chunks = []
    for meta in (response.model_extra or {}).get("vertex_ai_grounding_metadata", []):
        chunks.extend(meta.get("groundingChunks", []))
    return answer, chunks


async def web_search(query: str, num_results: int = 5) -> str:
    """Gemini(Google Search grounding)で検索し、要約テキスト+ソースURLを返す。"""
    try:
        answer, chunks = await _grounded_search(
            query,
            "次のクエリについてGoogle検索し、分かったことを日本語で簡潔に"
            f"まとめてください。\nクエリ: {query}",
        )
    except Exception as e:
        log.error(f"web_search error: {e}")
        return f"（検索に失敗しました: {e}）"

    answer = answer or "（検索結果を要約できませんでした）"

    # groundingメタデータからソースを取り出す。URIはvertexaisearchのリダイレクトURLだが、
    # そのままfetch_urlに渡せば実ページへ辿れる。
    sources = []
    for chunk in chunks:
        web = chunk.get("web", {})
        if web.get("uri"):
            sources.append(f"- {web.get('title', '(不明)')}: {web['uri']}")

    if sources:
        answer += "\n\n参照元(fetch_urlで詳細を読める):\n" + "\n".join(sources[:num_results])
    return answer


async def web_search_structured(query: str, num_results: int = 5) -> list:
    """OpenWebUIの外部検索エンジン(external)向け。[{link, title, snippet}, ...]を返す。

    snippetはgroundingChunksに含まれないため、要約文をそのまま全件のsnippetとして
    埋める(OpenWebUI側がlinkを実際にfetchして本文を取得するので実害は無い)。
    """
    try:
        answer, chunks = await _grounded_search(
            query,
            f"次のクエリについてGoogle検索してください。\nクエリ: {query}",
        )
    except Exception as e:
        log.error(f"web_search_structured error: {e}")
        return []

    results = []
    seen_uris = set()
    for chunk in chunks:
        web = chunk.get("web", {})
        uri = web.get("uri")
        if not uri or uri in seen_uris:
            continue
        seen_uris.add(uri)
        results.append({
            "link": uri,
            "title": web.get("title") or query,
            "snippet": answer[:300],
        })
        if len(results) >= num_results:
            break
    return results


async def fetch_url(url: str, max_chars: int = 4000) -> str:
    """指定したURLの内容を取得し、HTMLタグを除いたテキストを返す。"""
    if not url.startswith(("http://", "https://")):
        return "http(s)から始まるURLを指定してください。"
    # リダイレクトを自動追跡させると、外部の正規URLが内部アドレスへ302で
    # すり替える形のSSRFを許してしまうため、自動追跡は無効化し、
    # 1ホップずつ手動でリダイレクト先を再検証しながら辿る。
    try:
        async with aiohttp.ClientSession() as session:
            current_url = url
            for _ in range(5):
                hostname = urlparse(current_url).hostname or ""
                if await _resolve_is_blocked(hostname):
                    log.warning(f"fetch_url: 内部/プライベートアドレスへのアクセスを拒否: {current_url}")
                    return "拒否: 内部ネットワーク宛のURLは取得できません。"
                async with session.get(
                    current_url,
                    headers={"User-Agent": _UA},
                    timeout=_TIMEOUT,
                    allow_redirects=False,
                ) as resp:
                    if resp.status in (301, 302, 303, 307, 308):
                        location = resp.headers.get("Location")
                        if not location:
                            return "（取得に失敗しました: リダイレクト先が不明）"
                        current_url = str(resp.url.join(URL(location)))
                        continue
                    if resp.status != 200:
                        return f"（取得に失敗しました: HTTP {resp.status}）"
                    content_type = resp.headers.get("Content-Type", "")
                    if "text" not in content_type and "html" not in content_type:
                        return f"（テキスト系コンテンツではありません: {content_type}）"
                    raw = await resp.text(errors="ignore")
                    break
            else:
                return "（取得に失敗しました: リダイレクトが多すぎます）"
    except Exception as e:
        log.error(f"fetch_url error: {e}")
        return f"（取得に失敗しました: {e}）"

    text = _html_to_text(raw)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n…（以下省略）"
    return text
