# GPU推論ノードの二段構成(tool-calling専用モデル + qwen)構想

## 背景・動機

API課金(Gemini/DeepSeek)を減らしたい。GPU推論ノード(RTX3050Ti、
`guide/22_GPU推論ノード設定.md`)は導入済みで`Qwen2.5:7B-ollama-thirdwave`(qwen2.5:7b)が
litellm経由で使えるようになったが、qwen2.5:7bはtool-calling(関数呼び出し)の
判断が弱く、無関係な質問に架空のツールを呼ぼうとする不具合が実際に発生した
(`server/litellm/strip_tools_ollama_gpu.py`で`Qwen2.5:7B-ollama-thirdwave`宛のtools系パラメータを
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
  最後のターンだけ、`qwen2.5:7b`(tools無し、日本語強制のQwen2.5:7B-ollama-thirdwave)に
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
2. ✅ litellmに`Llama3-Groq-Tool-Use:8B-ollama-thirdwave`モデル枠を追加した(`litellm/config.yaml`、qwenの
   `Qwen2.5:7B-ollama-thirdwave`とは別枠。こちらはtoolsをstripしない。fallbackはgemini-2.5-flash-vertex)
3. ✅ 執事bot本番のtoolsスキーマ相当のテストケースで、tool要否判断の精度を検証した
   (上記「1段目モデルのtool判断精度の実地検証」参照。本番相当system promptで12/12)
4. ✅ `bot.py`に案Aのモデル切り替えロジックを実装した(`run_agent_turn`。新環境変数
   `TOOL_LLM_MODEL`/`BUTLER_TOOL_LLM_MODEL`が空なら従来通りLLM_MODEL一本で動く
   安全側デフォルト。`docker-compose.yml`・`.env.example`も追随)
5. **未着手(本番デプロイ・運用判断)**: ここから先はサーバー(kokko-server-pavilion)側の
   作業になる。
   - このリポジトリの変更をcommit・push → サーバー側で`git pull`
   - サーバーの`server/.env`に`BUTLER_TOOL_LLM_MODEL=Llama3-Groq-Tool-Use:8B-ollama-thirdwave`を設定
   - `docker compose up -d litellm butler-bot`で反映
   - 実際にDiscordで数日運用し、体感速度・精度・API費用削減効果を確認してから
     この設定を既定にするか判断(既定はまだ無効のままなので、上記を設定しない限り
     現状の動作に影響は無い)

## 関連

- `guide/22_GPU推論ノード設定.md` — GPU推論ノード本体のセットアップ・既知の制約
- `server/litellm/strip_tools_ollama_gpu.py` — qwen向けのtools除去+日本語強制hook
- `ai/src/agent_tools.py` / `ai/src/bot.py` — 執事botの既存tool-callingループ
- `plan/11_agent-control.md` — ホスト実行エージェント(Unixソケット)の権限設計

## 2026-08-01夜 追記: 本番投入後に発覚した重大バグと原因・修正(サーバー側で実施)

本番投入(`BUTLER_TOOL_LLM_MODEL`有効化)後、サーバー側セッションで動作検証したところ、
「今日どうも」という雑談に対して`run_shell`で`sudo apt-get update`を実行しようとする、
という危険な誤爆を実機(litellm経由・執事bot実物の15ツール定義)で確認した。
`classify_shell()`が非許可コマンドとして「要承認」判定するため自動実行はされないが、
雑談のたびに承認リアクションを求められかねない状態だった。

**原因判明: litellmの`model:`プレフィックスが間違っていた。**
`litellm/config.yaml`で`Llama3-Groq-Tool-Use:8B-ollama-thirdwave`の実体を
`model: ollama/llama3-groq-tool-use:8b`(`ollama/`プレフィックス)にしていたが、
litellmには`ollama/`(素朴な補完API相当)と`ollama_chat/`(Ollamaのネイティブ
`/api/chat`、tool-calling完全対応)という2つの別プロバイダがあり、**`ollama/`の方は
tools引き渡し・tool_calls解析が正しく機能せず**、以下のいずれかの壊れ方をしていた:

- tools定義が1個だけの簡易テスト → 無関係な質問でもほぼ毎回何かしらツールを誤爆
- 執事bot実物のsystem prompt(`SYSTEM_INSTRUCTION`+`AGENT_MODE_INSTRUCTION`)を使うと、
  ツール呼び出しの意図はあるのに構造化された`tool_calls`ではなく**生JSONをcontentテキストとして
  出力**してしまう(qwenの既知バグと同系統の症状)

同じプロンプト・同じtoolsをOllamaの`/api/chat`に**litellmを介さず直接**投げたところ、
雑談には何もツールを呼ばず、明確な要求(ファイル一覧等)には正しく`tool_calls`を
返した。これで原因がlitellmの`ollama/`プロバイダ側にあると確定。

**修正**: `litellm/config.yaml`の`Llama3-Groq-Tool-Use:8B-ollama-thirdwave`を
`model: ollama_chat/llama3-groq-tool-use:8b`に変更(サーバー側で適用・再起動・
再検証済み)。これで「無関係な雑談でrun_shellを誤爆する」という最も危険な症状は
再現しなくなった。

**まだ残る問題(未解決)**: 修正後も、本番system prompt下で「今日の予定を教えて」を
4回試したところ**1回しか`get_today_schedule`を呼ばなかった**(残り3回は「予定を
教えてほしいんですね、具体的に何が知りたいですか?」的な素通しの文章で終わった)。
危険な誤爆(過剰発火)は無くなったが、今度は**必要な時に呼ばれない(過小発火)**方向の
不安定さが残っている。

**ラップトップ側の以前の検証(このplanの「1段目モデルのtool判断精度の実地検証」節)
では本番相当promptで12/12成功したと報告されていたが、上記の再検証とは食い違う。**
考えられる要因: (1) サンプリングの揺らぎ(temperature未固定、試行回数が少ない)、
(2) ラップトップ側の検証方法がlitellm経由か直接Ollama呼び出しかの違い、
(3) その他プロンプト/tools定義の細部の違い。どちらが正しいかは追試が必要。

### 追試結果: temperature=0は逆効果だった(サーバー側で検証済み・2026-08-01)

「サンプリングの揺らぎが原因では」という仮説を検証するため、`temperature: 0`を
明示指定して「今日の予定を教えて」を6回試行したところ、**6/6全て`get_today_schedule`を
呼ばずに素通しの文章で終わった**(デフォルトtemperatureでの4回試行では1/4成功していた
のとは対照的)。つまりこのプロンプト+質問の組み合わせでは、「ツールを呼ばない」が
greedy(最も確率の高い)選択肢になっており、temperatureを下げるとむしろ確実に
ツールを呼ばなくなる。サンプリングの揺らぎのおかげでたまに正しい方に転ぶ、という
状態で、temperature調整では改善しないことが分かった。

### 次にやること(ラップトップ側で追加検証)

1. **`temperature: 0`は試したが逆効果だったため見送り**(上記参照)。config.yamlに
   temperature指定は追加していない
2. `Hermes-3-Llama-3.1-8B`を`ollama_chat/`プレフィックスで同条件(本番system prompt・
   実物の15ツール)比較する(このplanの候補モデル表参照)。「今日の予定を教えて」
   のような明確な要求で安定してtool_callsを返せるかを最低5回は試行して確認すること
3. どちらも安定しなければ、「1段目モデルにツール呼び出しを完全に委ねる」設計自体を
   再考する(例: キーワードベースの軽い事前フィルタと組み合わせる、get_today_scheduleの
   tool descriptionをより明確に書き直す、等)

### 教訓

- Ollama系モデルをlitellm経由でtool-calling目的に使う場合は**必ず`ollama_chat/`
  プレフィックスを使うこと**(`ollama/`はtool-calling用途では非推奨、素の補完用)。
  qwen系(`Qwen2.5:7B-ollama-thirdwave`等)は元々tools無効化(strip)しているため
  影響は無いが、tool-callingを使わせるモデルを今後追加する際は必ず`ollama_chat/`にする。
- モデルの信頼性検証は、簡易テストケースだけでなく**本番と全く同じsystem prompt・
  tools定義・呼び出し経路(litellm込み)**で行わないと、見かけ上良好でも本番で
  再現しない/逆に本番でしか顕在化しないバグを見逃す。

## 2026-08-02 追記: 真因は「system promptの長さ・複雑さ」だった(ラップトップ側で特定・修正)

上記「次にやること」を受けてラップトップ側(`kokko-rm7c-r35t`)で追試した。ollamaの
ネイティブ`/api/chat`(litellmの`ollama_chat/`が内部で叩くのと同じエンドポイント)に対し、
サーバー側と全く同じ条件(本番`SYSTEM_INSTRUCTION`+`AGENT_MODE_INSTRUCTION`を`persona_wanihakase.md`
込みで一字一句再現、実物の15 TOOLS)で「今日の予定を教えて」を6回試行したところ**3/6**
しか`get_today_schedule`を呼ばず、うち1回は**存在しない予定をその場で創作**していた
(サーバー側の1/4・0/6という不安定さを再現)。

一方、tool判断だけに絞った短いsystem prompt(ペルソナ・業務手順を含まない)に差し替えて
同じ試行をしたところ**6/6成功**。雑談・タスク確認・タスク追加・日記保存・シェル実行を
含む7カテゴリ×3回=21試行の広域テストでも16〜17/21(76〜81%)まで改善した
(本番プロンプトでは同種の広域テストは実施していないが、上記6回中3回失敗の傾向から
本番プロンプトの方が明確に悪いと判断できる)。

**結論: `llama3-groq-tool-use:8b`自体の精度不足ではなく、tool判断ステージに
ペルソナ+長大な業務手順(2900文字超)を丸ごと読ませていたことが主因。** tool判断
ステージの出力テキストはどのみち破棄され(案Aでは最終回答はqwenが別途生成する)、
ペルソナを読ませる必要はそもそも無い。

**修正(実装済み)**: `ai/src/bot.py`の`run_agent_turn`に`TOOL_STAGE_SYSTEM_PROMPT`
(tool判断専用の短いsystem prompt)を追加し、`TOOL_LLM_MODEL`が設定されている間は
tool判断の各ターンだけこの短いpromptを使うようにした。最終回答生成(`LLM_MODEL`への
呼び出し)は従来通り本来の`messages`(ペルソナ入り)を使うため、キャラクター性は失われない。

### Hermes-3-Llama-3.1-8Bとの比較(完了)

同じ短いtool専用promptで`hermes3:8b`(ollama_chat/経由)も検証。結果は**17/21**で
`llama3-groq-tool-use:8b`(16〜17/21)とほぼ互角だが、弱点のカテゴリが逆:

| モデル | 弱いカテゴリ | 強いカテゴリ |
|---|---|---|
| `llama3-groq-tool-use:8b` | `run_shell`(0〜1/3) | 雑談・スケジュール・日記保存 |
| `hermes3:8b` | `save_diary`(1/3) | 雑談・スケジュール・**run_shell(3/3)** |

明確な優劣が無いため、モデル差し替えは見送り、**まず上記の軽量prompt修正を本採用**する。
`hermes3:8b`はラップトップにpull済みなので、本採用後も`run_shell`の信頼性が実運用で
問題になるようなら差し替え候補として温存する。

### OpenWebUI: qwen3の中間サイズを追加

qwen3:14bは「回答の質は良いが遅すぎる」との評価だったため、同じqwen3系で`qwen3:8b`を
追加した(`Qwen3:8B-ollama-thirdwave`)。Q4で約6GB、CPU/GPU分散54%/46%(14bは74%/26%)。
`think:false`込みで簡単な質問13秒台、やや複雑な質問(倒立振子の制御理論など)でも
20秒台まで短縮でき、回答品質はqwen3:14bと同系統を維持。OpenWebUIでの日常使いは
こちらを既定候補とする(詳細: `guide/22`)。

### その他の修正

- `litellm/config.yaml`の回答専用qwen系モデル(`Qwen2.5:7B-ollama-thirdwave`/
  `Qwen3:14B-ollama-thirdwave`/`Qwen3:8B-ollama-thirdwave`/`Qwen2.5-Coder:14B-ollama-thirdwave`)
  もすべて`ollama/`→`ollama_chat/`プレフィックスに統一
  (サーバー側で判明した`ollama/`の不具合はtool-calling以外にも影響する可能性があり、
  `think:false`のようなカスタムパラメータ転送にも関わる可能性があるため予防的に変更。
  この変更自体の効果は個別に未検証)。

### 残課題

- `run_shell`カテゴリの信頼性が`llama3-groq-tool-use:8b`単体では引き続き弱い
  (軽量prompt適用後も0〜1/3)。実運用で問題が出るようなら、(1) `run_shell`のtool
  descriptionをより明確に書き直す、(2) `hermes3:8b`への差し替え、のいずれかを検討
- `think:false`が`ollama_chat/`経由で実際にqwen3系へ届いているかは未検証のまま
  (`ollama/`→`ollama_chat/`変更で改善している可能性はあるが未確認)。デプロイ後に
  OpenWebUIで`Qwen3:8B-ollama-thirdwave`に軽い質問をして速やかに(15秒前後)返るか確認すること
