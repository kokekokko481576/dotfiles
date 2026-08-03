"""
GPU推論ノード(RTX3050Tiラップトップ)上の「回答専用」モデル群
(Qwen2.5:7B-ollama-thirdwave, Qwen3:14B-ollama-thirdwave, Qwen3:8B-ollama-thirdwave,
Qwen2.5-Coder:14B-ollama-thirdwave, GPT-OSS:20B-ollama-thirdwave,
Qwen2.5:3B-ollama-thirdwave, Gemma3:27B-ollama-thirdwave。model_nameの命名は
"<モデル名>:<パラメータ数>B-ollama-thirdwave"で統一)向けのlitellm pre-call hook。
tool-calling専用の`Llama3-Groq-Tool-Use:8B-ollama-thirdwave`はこの対象外
(TARGET_MODELSに含めない。toolsが必要な役目なのでstripしてはいけない)。

1. tools/functions付きリクエストを渡されると、実際には無関係なツールのJSON
   スキーマをそのまま出力してしまう(量子化モデルのtool-calling処理が弱い
   ための既知の不具合、qwen2.5:7bで実際に発生した)。OpenWebUI側がどんな経路であれ
   "tools"/"tool_choice"/"functions"を付けてこれらのモデルにリクエストしてきた場合、
   litellmの手前でその場でstripする。モデルにツールを使うか判断させる必要はなく、
   単純なif分岐で十分。

2. qwen系は多言語混在(英語で聞かれた単語を中国語で答える等)しがちなため、
   日本語で答えるよう指示するsystem messageを先頭に強制的に挿入する。

3. qwen3系(Qwen3:14B-ollama-thirdwave/Qwen3:8B-ollama-thirdwave)は既定でthinking(<think>ブロックでの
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

4. `gpt-oss:20b`(GPT-OSS:20B-ollama-thirdwave)は上記qwen3の`think`とは別の推論制御
   方式(reasoning effort)を持つが、この変更時点でON/OFF切替方法は未確認・未使用。
   常に推論過程を経るため簡単な質問でも約75秒かかる(実測)。THINKING_MODELSには
   含めていない(thinkキーを送っても意味を持たない可能性が高いため)。

5a. `gemma3:27b`(Gemma3:27B-ollama-thirdwave)は「5分程度まで待てる」との要望で
   追加(2026-08-03)。Q4で約17GBあり、このラップトップの実RAM(14GB)+VRAM(4GB)を
   超えるためswapに大きくあふれる(実測でswap使用量2.0GB→3.7GBまで増加、高止まり)が、
   前段で不採用にした32B級(19GB超、19分待っても応答なしで強制終了)とは違い、
   実測約4分(234秒、内訳: ロード32秒+生成182秒)で応答が完了することを確認できた。
   thinkingモードは持たないため通常のqwen系と同様にTARGET_MODELSに含めるのみで良い。

5b. OpenWebUIで「回答が途中で止まる」不具合の原因判明(2026-08-02〜03)。Ollamaは
   クライアントが明示しない限り`num_ctx`(コンテキスト長)の既定値4096で動作する
   (モデル自体はqwen3で40960等、実際にはもっと長いコンテキストに対応しているのに、
   ollama実行時は4096に切り詰められていた。`ollama ps`のcontext_lengthで実測確認)。
   会話が長くなる/システムプロンプトが長いと4096をすぐ超え、生成が途中で
   打ち切られる。litellm経由でリクエストのトップレベルに`num_ctx`を指定すると
   実際に反映されることを実測確認したため、ここで全モデル一律8192に引き上げている
   (TARGET_MODELS+tool-calling専用のllama3-groq-tool-use:8bも対象。4GB VRAMなので
   上げすぎるとメモリを圧迫する点に注意。8192でも不足するようならさらに引き上げる)。

詳細: guide/22_GPU推論ノード設定.md
"""

from litellm.integrations.custom_logger import CustomLogger

TARGET_MODELS = {
    "Qwen2.5:7B-ollama-thirdwave",
    "Qwen3:14B-ollama-thirdwave",
    "Qwen3:8B-ollama-thirdwave",
    "Qwen2.5-Coder:14B-ollama-thirdwave",
    "GPT-OSS:20B-ollama-thirdwave",
    "Qwen2.5:3B-ollama-thirdwave",
    "Gemma3:27B-ollama-thirdwave",
}
# num_ctx引き上げの対象は、tools剥ぎ取りの対象(TARGET_MODELS)に
# tool-calling専用モデルも加えた全GPU推論ノードモデル。
ALL_OLLAMA_GPU_MODELS = TARGET_MODELS | {"Llama3-Groq-Tool-Use:8B-ollama-thirdwave"}
DEFAULT_NUM_CTX = 8192
THINKING_MODELS = {"Qwen3:14B-ollama-thirdwave", "Qwen3:8B-ollama-thirdwave"}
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
        if model in ALL_OLLAMA_GPU_MODELS and "num_ctx" not in data:
            data["num_ctx"] = DEFAULT_NUM_CTX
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
