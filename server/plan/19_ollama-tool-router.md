# GPU推論ノードの二段構成(tool-calling専用モデル + qwen)構想

## 背景・動機

API課金(Gemini/DeepSeek)を減らしたい。GPU推論ノード(RTX3050Ti、
`guide/22_GPU推論ノード設定.md`)は導入済みで`ollama-thirdwave-qwen2.5:7b`(qwen2.5:7b)が
litellm経由で使えるようになったが、qwen2.5:7bはtool-calling(関数呼び出し)の
判断が弱く、無関係な質問に架空のツールを呼ぼうとする不具合が実際に発生した
(`server/litellm/strip_tools_ollama_gpu.py`で`ollama-thirdwave-qwen2.5:7b`宛のtools系パラメータを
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

**2026-08-01訂正**: 当初はVRAM 8GB(RTX3060Ti)前提で8B級モデルを候補にしていたが、
実機(`kokko-rm7c-r35t`)を`nvidia-smi`で確認したところ実VRAMは4GB(RTX3050Ti)だった
(詳細: `plan/01_hardware.md`)。既に運用中の`qwen2.5:7b`(Q4, ディスク上4.7GB)単体でも
`ollama ps`で47%/53% CPU/GPU分散になっている。

**2026-08-01追記(本人確認)**: このCPU/GPU分散のデメリットは推論速度の低下のみ
(GPUよりCPU側が遅い分、生成トークン/秒が落ちる)。qwen2.5:7bが現にその分散状態で
動いており、体感速度は現状のままで問題ないとの確認が取れたため、tool-calling担当も
7B/8B級のままで進めてよい。一時4GB向けの小型モデル(granite3.3:2b/qwen3:4b)に
差し替える案を検討したが、速度が許容範囲内なら精度面で有利な7B/8B級を優先する
以下の方針に戻す。

| モデル | 特徴 |
|--------|------|
| `llama3-groq-tool-use:8b`(第一候補) | Groq公開。Llama3 8Bをtool-calling精度だけに絞ってファインチューン。Berkeley Function Calling Leaderboard上位。Q4で5GB程度、qwen2.5:7bと同様にVRAM(4GB)からあふれてCPU/GPU分散になる見込みだが、qwen2.5:7bの現状と同程度の速度低下であれば許容範囲 |
| `Hermes-3-Llama-3.1-8B`(次点) | 汎用の会話品質とtool-use両方バランス型。tool-calling専門ほどの精度は無いが、より柔軟 |
| `granite3.3:2b` / `qwen3:4b`(参考・保留) | 4GB VRAMに余裕を持って収まる小型候補。もし7B/8B級で実際の速度低下が許容範囲を超えた場合の代替として保持しておく |

## アーキテクチャ案

### 案A: `bot.py`の既存tool-callingループを流用(推奨)

`ai/src/bot.py`は既に「モデルにtools付きでリクエスト→tool_calls返ってきたら
`agent_tools.py`で実行→結果を会話に追加→再度モデルへ」というループを持っている。
これを流用し、ループの**モデルだけ動的に切り替える**:

- ループの各ターンで、モデルにtools付きでリクエストする部分は`llama3-groq-tool-use:8b`
  を使う(tool呼び出しの要否判断・実行はこちらが担当)
- モデルがtool_callsを返さなくなった(=会話を締めくくる最終応答を生成する)
  最後のターンだけ、`qwen2.5:7b`(tools無し、日本語強制のollama-thirdwave-qwen2.5:7b)に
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

- **VRAM制約によるCPU/GPU分散(実測・許容範囲と確認済み)**: 実VRAMは4GB(RTX3050Ti)で、
  qwen2.5:7b単体でも47%/53% CPU/GPU分散(`ollama ps`実測、2026-08-01)。`llama3-groq-tool-use:8b`
  も同様の分散になる見込みだが、デメリットは推論速度の低下のみで、qwen2.5:7bの
  現状の速度で本人の許容範囲内であることを確認済み(2026-08-01)。2モデル同時ロードは
  不可能なため、Ollamaは毎ターンアンロード→ロードを行う点は変わらず、1ターンごとに
  数秒〜十数秒の追加遅延は引き続き実測で確認すること。
- **1段目モデルのtool判断精度の実地検証(完了・良好、2026-08-01)**: `llama3-groq-tool-use:8b`に
  実際の`agent_tools.py`のTOOLS(15個)を渡し、ollama OpenAI互換API(`/v1/chat/completions`)へ
  直接テストケースを送って検証した(スクリプトはこのセッションの一時ファイルで使い捨て、
  リポジトリには残していない)。
  - 簡易system promptでも雑談5件は1つもツールを誤爆せず(qwenの既知バグは再現しない)、
    `list_tasks`/`get_today_schedule`/`web_search`/`update_progress`は一発で正しく呼べた
    (計9/12)。
  - `create_task`/`save_diary`/`run_shell`の3件は簡易promptだと「ツールを呼ばず提案文だけ
    返す」形で外したが、bot.py実物の`AGENT_MODE_INSTRUCTION`相当(積極的にツールを使えと
    明示する詳細指示)に差し替えたところ3/3とも正しいツール名・引数で呼べた。
  - 結論: 本番相当のsystem promptを使う前提であれば`llama3-groq-tool-use:8b`の精度は
    十分。追加モデルの比較検討は不要と判断し、このまま案Aの実装に進む。
- **既存fallback方針との整合**: GPU推論ノードはdual bootで常時起動保証が無い
  (`guide/22`参照)。1段目・2段目どちらのモデル呼び出しが失敗/タイムアウトしても
  litellmの`num_retries`/`fallbacks`で最終的にGemini/DeepSeekへ落ちる、という
  既存の安全網は維持する。
- **コスト削減効果の見積もり**: 執事botは既にGemini 2.5 Flash(安価なティア)を
  使っており、切り替えによる実際の$削減幅は小さい可能性がある。本格導入前に
  現状の月間API費用を確認しておくと判断しやすい。

## 進め方(次のステップ)

1. ✅ (本人・ラップトップ側) `ollama pull llama3-groq-tool-use:8b`を実行し、`ollama ps`で
   実際のCPU/GPU分散・ロード時間を確認した(2026-08-01。50%/50% CPU/GPU、qwen2.5:7bと
   同程度)
2. ✅ litellmに`ollama-thirdwave-llama3-groq-tool-use:8b`モデル枠を追加した(`litellm/config.yaml`、qwenの
   `ollama-thirdwave-qwen2.5:7b`とは別枠。こちらはtoolsをstripしない。fallbackはgemini-2.5-flash-vertex)
3. ✅ 執事bot本番のtoolsスキーマ相当のテストケースで、tool要否判断の精度を検証した
   (上記「1段目モデルのtool判断精度の実地検証」参照。本番相当system promptで12/12)
4. ✅ `bot.py`に案Aのモデル切り替えロジックを実装した(`run_agent_turn`。新環境変数
   `TOOL_LLM_MODEL`/`BUTLER_TOOL_LLM_MODEL`が空なら従来通りLLM_MODEL一本で動く
   安全側デフォルト。`docker-compose.yml`・`.env.example`も追随)
5. **未着手(本番デプロイ・運用判断)**: ここから先はサーバー(kokko-server-pavilion)側の
   作業になる。
   - このリポジトリの変更をcommit・push → サーバー側で`git pull`
   - サーバーの`server/.env`に`BUTLER_TOOL_LLM_MODEL=ollama-thirdwave-llama3-groq-tool-use:8b`を設定
   - `docker compose up -d litellm butler-bot`で反映
   - 実際にDiscordで数日運用し、体感速度・精度・API費用削減効果を確認してから
     この設定を既定にするか判断(既定はまだ無効のままなので、上記を設定しない限り
     現状の動作に影響は無い)

## 関連

- `guide/22_GPU推論ノード設定.md` — GPU推論ノード本体のセットアップ・既知の制約
- `server/litellm/strip_tools_ollama_gpu.py` — qwen向けのtools除去+日本語強制hook
- `ai/src/agent_tools.py` / `ai/src/bot.py` — 執事botの既存tool-callingループ
- `plan/11_agent-control.md` — ホスト実行エージェント(Unixソケット)の権限設計
