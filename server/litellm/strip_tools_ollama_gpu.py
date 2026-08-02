"""
GPU推論ノード(RTX3050Tiラップトップ)上の「回答専用」モデル群
(ollama-thirdwave-qwen2.5:7b, ollama-thirdwave-qwen3:14b, ollama-thirdwave-qwen3:8b,
ollama-thirdwave-qwen2.5-coder:14b, ollama-thirdwave-gpt-oss:20b,
ollama-thirdwave-qwen2.5:3b。model_nameの命名は
"ollama-thirdwave-<モデル名>:<パラメータ数>b"で統一)向けのlitellm pre-call hook。
tool-calling専用の`ollama-thirdwave-llama3-groq-tool-use:8b`はこの対象外
(TARGET_MODELSに含めない。toolsが必要な役目なのでstripしてはいけない)。

1. tools/functions付きリクエストを渡されると、実際には無関係なツールのJSON
   スキーマをそのまま出力してしまう(量子化モデルのtool-calling処理が弱い
   ための既知の不具合、qwen2.5:7bで実際に発生した)。OpenWebUI側がどんな経路であれ
   "tools"/"tool_choice"/"functions"を付けてこれらのモデルにリクエストしてきた場合、
   litellmの手前でその場でstripする。モデルにツールを使うか判断させる必要はなく、
   単純なif分岐で十分。

2. qwen系は多言語混在(英語で聞かれた単語を中国語で答える等)しがちなため、
   日本語で答えるよう指示するsystem messageを先頭に強制的に挿入する。

3. qwen3系(ollama-thirdwave-qwen3:14b/-qwen3:8b)は既定でthinking(<think>ブロックでの
   長い思考過程)が有効で、簡単な質問でも1〜2分以上かかることをollama直叩き
   (`/api/chat`に`"think": false`)で実測・改善確認済み。ここでは呼び出し側が明示的に
   "think"を指定していない場合のみthink:falseを補うようにしているが、litellmがこの
   カスタムトップレベルキーをollamaへそのまま転送するかはこの変更時点で未検証
   (2026-08-01: `model:`を`ollama_chat/`プレフィックスに変更したので、`ollama/`プレフィックス
   使用時より転送される可能性は上がったはず)。デプロイ後、OpenWebUIでqwen3系に軽い質問を
   して速やかに返るか確認すること(qwen3:8bならload込み15秒前後、qwen3:14bなら50秒前後が
   ラップトップでの実測値)。効いていなければ、OpenWebUI側のReasoning/Thinkingトグルを
   手動でOFFにする運用に切り替える(モデル自体はthinking対応モデルとして
   認識されるはずなので、OpenWebUIが独自にトグルを出す可能性が高い)。
   なお`qwen3:4b`はthink:falseを送っても思考モードが無効化されないことを実測で確認した
   (4Bだけの個体差か不明)ため採用を見送っている。THINKING_MODELSに追加しないこと。

4. `gpt-oss:20b`(ollama-thirdwave-gpt-oss:20b)は上記qwen3の`think`とは別の推論制御
   方式(reasoning effort)を持つが、この変更時点でON/OFF切替方法は未確認・未使用。
   常に推論過程を経るため簡単な質問でも約75秒かかる(実測)。THINKING_MODELSには
   含めていない(thinkキーを送っても意味を持たない可能性が高いため)。

詳細: guide/22_GPU推論ノード設定.md
"""

from litellm.integrations.custom_logger import CustomLogger

TARGET_MODELS = {
    "ollama-thirdwave-qwen2.5:7b",
    "ollama-thirdwave-qwen3:14b",
    "ollama-thirdwave-qwen3:8b",
    "ollama-thirdwave-qwen2.5-coder:14b",
    "ollama-thirdwave-gpt-oss:20b",
    "ollama-thirdwave-qwen2.5:3b",
}
THINKING_MODELS = {"ollama-thirdwave-qwen3:14b", "ollama-thirdwave-qwen3:8b"}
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
        model = data.get("model")
        if model in TARGET_MODELS:
            for key in STRIP_KEYS:
                data.pop(key, None)
            messages = data.get("messages")
            if isinstance(messages, list):
                messages.insert(0, JAPANESE_SYSTEM_MESSAGE)
            if model in THINKING_MODELS and "think" not in data:
                data["think"] = False
        return data


strip_tools_instance = StripToolsForOllamaGpu()
