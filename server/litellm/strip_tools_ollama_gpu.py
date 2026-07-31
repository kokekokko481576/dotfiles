"""
ollama-gpu(qwen2.5:7b, RTX3060Tiラップトップ)はtools/functions付きリクエストを
渡されると、実際には無関係なツールのJSONスキーマをそのまま出力してしまう
(量子化7B級モデルのtool-calling処理が弱いための既知の不具合)。

OpenWebUI側がどんな経路であれ"tools"/"tool_choice"/"functions"を付けて
このモデルにリクエストしてきた場合、litellmの手前でその場でstripする。
モデルにツールを使うか判断させる必要はなく、単純なif分岐で十分なので
ここで機械的に落とす。詳細: guide/22_GPU推論ノード設定.md
"""

from litellm.integrations.custom_logger import CustomLogger

TARGET_MODEL = "ollama-gpu"
STRIP_KEYS = ("tools", "tool_choice", "functions", "function_call")


class StripToolsForOllamaGpu(CustomLogger):
    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        if data.get("model") == TARGET_MODEL:
            for key in STRIP_KEYS:
                data.pop(key, None)
        return data


strip_tools_instance = StripToolsForOllamaGpu()
