# GPU推論ノードの二段構成(tool-calling専用モデル + qwen)構想

## 背景・動機

API課金(Gemini/DeepSeek)を減らしたい。GPU推論ノード(RTX3060Ti、
`guide/22_GPU推論ノード設定.md`)は導入済みで`ollama-gpu`(qwen2.5:7b)が
litellm経由で使えるようになったが、qwen2.5:7bはtool-calling(関数呼び出し)の
判断が弱く、無関係な質問に架空のツールを呼ぼうとする不具合が実際に発生した
(`server/litellm/strip_tools_ollama_gpu.py`で`ollama-gpu`宛のtools系パラメータを
機械的に剥ぎ取ることで応急処置済み)。

執事Discord bot(`ai/src/bot.py`)は`run_shell`/`create_task`/`create_calendar_event`/
`save_diary`など16個のツール呼び出しが本体機能であり([[server-gpu-node]]参照)、
tool-callingを剥ぎ取ったqwenでは執事botの代替にならない。

## アイデア: 「得意分野で分業」させる二段構成

1段目(tool-calling専門モデル)に「このメッセージにツールが必要か、必要なら
どのツールか」だけを判断・実行させ、2段目(qwen)に「(ツール結果を踏まえた)
自然な日本語での最終回答の生成」だけを担当させる。1モデルに両方やらせず、
各モデルの得意分野だけを使う分業構成。

## 候補モデル(1段目・tool-calling担当)

VRAM 8GB(RTX3060Ti)に収まる、tool-calling精度を重視してファインチューンされた
8B級モデル:

| モデル | 特徴 |
|--------|------|
| `llama3-groq-tool-use:8b`(第一候補) | Groq公開。Llama3 8Bをtool-calling精度だけに絞ってファインチューン。Berkeley Function Calling Leaderboard上位。Q4で5GB程度、qwen2.5:7bとほぼ同じVRAM帯 |
| `Hermes-3-Llama-3.1-8B`(次点) | 汎用の会話品質とtool-use両方バランス型。tool-calling専門ほどの精度は無いが、より柔軟 |

## アーキテクチャ案

### 案A: `bot.py`の既存tool-callingループを流用(推奨)

`ai/src/bot.py`は既に「モデルにtools付きでリクエスト→tool_calls返ってきたら
`agent_tools.py`で実行→結果を会話に追加→再度モデルへ」というループを持っている。
これを流用し、ループの**モデルだけ動的に切り替える**:

- ループの各ターンで、モデルにtools付きでリクエストする部分は`llama3-groq-tool-use`
  を使う(tool呼び出しの要否判断・実行はこちらが担当)
- モデルがtool_callsを返さなくなった(=会話を締めくくる最終応答を生成する)
  最後のターンだけ、`qwen2.5:7b`(tools無し、日本語強制のollama-gpu)に
  同じ会話履歴を渡して自然な日本語の最終回答を生成させ、それを執事botの
  返答として採用する

利点: 新しいサービスを作らずbot.py内の分岐だけで実現できる。ツール実行部分は
既存の`agent_tools.py`をそのまま使えるので二重実装にならない。

### 案B: 汎用ルーターサービスを新設(非推奨・複雑)

`search-bridge`と同様の独立サービスとして「1段目→(必要なら実行)→2段目」を
1つのOpenAI互換エンドポイントとして公開し、litellmに新モデルとして登録する案。
OpenWebUIからも使えるようになる利点はあるが、`run_shell`等のツール実行には
`agent_tools.py`と同じホスト実行エージェント(Unixソケット、`plan/11_agent-control.md`)
へのアクセスが必要で、OpenWebUIコンテナ側にはその権限を持たせたくない
(執事bot専用の権限がOpenWebUI経由で使えてしまうのはセキュリティ上望ましくない)。
そのため案Aを推奨し、この案は保留。

## 未検証・要検討事項(実装前に確認すること)

- **VRAM制約による切り替え遅延**: RTX3060Ti 8GBでは8B級モデルを2つ同時ロードするのは
  厳しく、Ollamaはリクエストのたびにモデルを入れ替える(アンロード→ロード)可能性が高い。
  1ターンごとに数秒〜十数秒の追加遅延が発生しうる。特に「tool不要な雑談」の場合でも
  1段目→2段目の2回モデルを跨ぐなら、実質2回分のロード待ちが乗る。体感速度への
  影響を実際に計測してから本採用するかどうか判断する。
- **1段目モデルのtool判断精度の実地検証**: `llama3-groq-tool-use:8b`がqwenのように
  無関係な質問に架空ツールを呼ぼうとしないか、実際に執事botのツールスキーマ
  (`agent_tools.py`のTOOLS)を渡して複数パターンでテストしてから本採用する。
- **既存fallback方針との整合**: GPU推論ノードはdual bootで常時起動保証が無い
  (`guide/22`参照)。1段目・2段目どちらのモデル呼び出しが失敗/タイムアウトしても
  litellmの`num_retries`/`fallbacks`で最終的にGemini/DeepSeekへ落ちる、という
  既存の安全網は維持する。
- **コスト削減効果の見積もり**: 執事botは既にGemini 2.5 Flash(安価なティア)を
  使っており、切り替えによる実際の$削減幅は小さい可能性がある。本格導入前に
  現状の月間API費用を確認しておくと判断しやすい。

## 進め方(次のステップ)

1. (本人・ラップトップ側) `ollama pull llama3-groq-tool-use:8b`を実行
2. litellmに`ollama-gpu-tools`のような別モデル枠を追加(qwenの`ollama-gpu`とは
   別枠。こちらはtoolsをstripしない)
3. 執事bot本番のtoolsスキーマ相当のテストケースで、tool要否判断の精度を検証
   (誤って`run_shell`等を呼ぼうとしないか、逆に必要な時に呼べるか)
4. 精度に問題なければ、案Aの方針で`bot.py`にモデル切り替えロジックを実装
5. 実際にDiscordで数日運用してみて、体感速度・精度・API費用削減効果を確認してから
   `BUTLER_LLM_MODEL`の既定値を切り替えるか判断

## 関連

- `guide/22_GPU推論ノード設定.md` — GPU推論ノード本体のセットアップ・既知の制約
- `server/litellm/strip_tools_ollama_gpu.py` — qwen向けのtools除去+日本語強制hook
- `ai/src/agent_tools.py` / `ai/src/bot.py` — 執事botの既存tool-callingループ
- `plan/11_agent-control.md` — ホスト実行エージェント(Unixソケット)の権限設計
