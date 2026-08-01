"""
ollama-gpu(qwen2.5:7b, RTX3060Tiラップトップ)向けのlitellm pre-call hook。

1. tools/functions付きリクエストを渡されると、実際には無関係なツールのJSON
   スキーマをそのまま出力してしまう(量子化7B級モデルのtool-calling処理が弱い
   ための既知の不具合)。OpenWebUI側がどんな経路であれ"tools"/"tool_choice"/
   "functions"を付けてこのモデルにリクエストしてきた場合、litellmの手前で
   その場でstripする。モデルにツールを使うか判断させる必要はなく、単純な
   if分岐で十分。

2. qwen2.5:7bは多言語混在(英語で聞かれた単語を中国語で答える等)しがちなため、
   日本語で答えるよう指示するsystem messageを先頭に強制的に挿入する。

詳細: guide/22_GPU推論ノード設定.md
"""

from litellm.integrations.custom_logger import CustomLogger

TARGET_MODEL = "ollama-gpu"
STRIP_KEYS = ("tools", "tool_choice", "functions", "function_call")
JAPANESE_SYSTEM_MESSAGE = {
    "role": "system",
    "content": (
        "You must always respond in Japanese (日本語), regardless of what language "
        "the user's message is written in. Never respond in Chinese or English. "
        "必ず日本語で応答してください。中国語や英語で答えることは禁止です。"
        "ユーザーが日本語以外の言語で書いても、返答は必ず日本語にしてください。"
        "ユーザーが明示的に別の言語での返答を求めた場合のみ、その言語で答えてください。"
    ),
}


class StripToolsForOllamaGpu(CustomLogger):
    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        if data.get("model") == TARGET_MODEL:
            for key in STRIP_KEYS:
                data.pop(key, None)
            messages = data.get("messages")
            if isinstance(messages, list):
                messages.insert(0, JAPANESE_SYSTEM_MESSAGE)
        return data


strip_tools_instance = StripToolsForOllamaGpu()
