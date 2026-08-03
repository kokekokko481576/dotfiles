# GPU推論ノード設定(RTX3050Ti dual bootラップトップ)

母艦(kokko-server-pavilion)はGPU無しでCPU推論のみ(`plan/01_hardware.md`)。
自室にあるRTX3050Ti搭載ラップトップ(VRAM 4GB)をdual boot化し、Linux起動時だけOllamaの
GPU推論を受け持たせる「計算担当」ノードにする(`plan/04_ai-butler.md` Phase 2)。

**2026-08-01訂正**: 導入初期のdocsはRTX3060Ti(8GB)と誤記していたが、実機
(`kokko-rm7c-r35t`)は`nvidia-smi`確認でRTX3050Ti Laptop GPU(VRAM 4GB)。以下の
VRAM関連の記述は4GB基準に読み替えること。

## 前提

- ラップトップ側にUbuntuをdual bootで導入済み(Windowsは残したまま)
- このdotfilesをラップトップ側にもclone済み、`install.sh`で通常の開発環境セットアップ済み
- ラップトップはTailscaleの同じtailnetに参加させる

## 電源運用ルール(重要)

このラップトップは電源周りの事情で「ゲーム等GPUフル稼働が続く負荷だと、ACアダプタの
供給を上回ってバッテリーが減っていく」という制約がある。一方で、**アイドル〜軽負荷なら
繋ぎっぱなしで全く問題ない**ことを確認済み。LLM推論は基本的に数秒〜数十秒のバーストで、
ゲームのように何十分もGPU張り付きにはならないため:

- **Linux側は普段から起動しっぱなしでOK**。Wake-on-LANのような遠隔起動の仕組みは
  あえて作っていない(`plan/09_improvements.md`参照。当初検討したが電源事情の制約から見送り)。
- ゲームなど本当にGPUをフル稼働させ続けたい時だけWindows側に切り替える。
- 長時間の連続生成ジョブ(大きめのバッチ処理など)を投げる予定がある場合の保険として、
  GPUの消費電力上限をACアダプタの供給内に収める設定が有効:
  ```bash
  # 現在の上限確認
  nvidia-smi -q -d POWER | grep -A2 "Power Limit"
  # 例: 90Wに制限(ACアダプタのW数に応じて調整。永続化は別途 nvidia-persistenced か
  # systemdサービス化が必要、都度設定でよければそのままでOK)
  sudo nvidia-smi -pl 90
  ```

## セットアップ手順

### 1. ラップトップ側

```bash
cd ~/dotfiles/server
bash scripts/setup_gpu_node.sh          # 既定モデル: qwen2.5:7b (8GB VRAM想定)
# 別モデルを使いたい場合:
bash scripts/setup_gpu_node.sh llama3.1:8b
```

やること:
- NVIDIA GPU検出確認
- Tailscaleの導入・接続確認
- Ollama導入、`OLLAMA_HOST=0.0.0.0:11434`にsystemd drop-inで変更(既定は127.0.0.1のみ待受のため)
- ufwで「Tailscale以外からの着信は拒否」に設定(母艦と同じ`plan/08_security.md`のパターン。
  確認プロンプトあり)
- 指定モデルのpull

完了すると、このマシンのTailscaleホスト名が表示される。

### 2. 母艦(kokko-server-pavilion)側

`server/.env`に追記:

```
GPU_NODE_OLLAMA_URL=http://<ラップトップのtailscale名>:11434
```

`server/litellm/config.yaml`の`Qwen2.5:7B-ollama-thirdwave`モデルが、ラップトップ側でpullしたモデルと
一致しているか確認(既定は`ollama_chat/qwen2.5:7b`で揃えてある。別モデルにした場合は
`model: ollama_chat/<モデル名>`を書き換える。**`ollama/`プレフィックスではなく`ollama_chat/`を
使うこと** — `ollama/`はtool-calling処理やカスタムパラメータの転送が壊れることが実測で
判明している。詳細は`plan/19_ollama-tool-router.md`の「2026-08-01夜」以降の追記参照)。

反映:

```bash
cd ~/dotfiles/server
git pull
docker compose restart litellm  # config.yamlはbind mountなので up -d では再読み込みされない
```

### 3. 疎通確認

```bash
# 母艦から直接
curl http://<ラップトップのtailscale名>:11434/api/tags

# litellm経由(OpenWebUIのモデル一覧に "Qwen2.5:7B-ollama-thirdwave" が出ていれば登録済み)
```

OpenWebUIは既にlitellmをconnection登録済みのため、`Qwen2.5:7B-ollama-thirdwave`は追加設定なしで
モデル選択ドロップダウンに自動的に出てくる。

## OpenWebUI向けの追加モデル(2026-08-01追加)

qwen2.5:7bより上位のモデルもいくつか追加した。用途に応じて使い分ける想定。
いずれもラップトップ側で`ollama pull <モデル名>`し、`litellm/config.yaml`に
model_list枠を追加するだけでOpenWebUIのドロップダウンに出てくる(`Qwen2.5:7B-ollama-thirdwave`と
同じ仕組み)。

| model_name(litellm) | Ollamaモデル | 用途 | 実測メモ |
|---|---|---|---|
| `Qwen3:14B-ollama-thirdwave` | `qwen3:14b` | 制御工学・一般的な工学質問・雑談など汎用の上位互換。ただし遅い | Q4で約10GB、CPU/GPU分散は74%/26%。**既定でthinkingモードが有効**で、簡単な質問でも1〜2分以上かかる(実測でタイムアウトした)。`think:false`指定で約50秒(ロード込み)まで短縮できることを確認。「賢いが遅すぎる」との評価だったため、下の`qwen3:8b`を中間サイズとして追加した |
| `Qwen3:8B-ollama-thirdwave`(2026-08-01追加) | `qwen3:8b` | qwen3:14bとqwen2.5:7bの中間。**OpenWebUIでの日常使いの既定候補** | Q4で約6GB、CPU/GPU分散54%/46%(14bは74%/26%)とGPUに乗る比率が高い。`think:false`込みで簡単な質問13秒台、やや複雑な質問(倒立振子の制御理論など)でも20秒台。質問品質はqwen3:14bと同系統で維持されていると実測で確認 |
| `Qwen2.5-Coder:14B-ollama-thirdwave` | `qwen2.5-coder:14b` | 個人開発の相談・このサーバー自体の設定(docker-compose/yaml等)に関する質問 | Q4で約9GB。1回の応答で約35秒(ロード込み約53秒)、docker-composeのhealthcheck構文などは実用的な精度で回答できた |
| `GPT-OSS:20B-ollama-thirdwave`(2026-08-02追加) | `gpt-oss:20b` | 「思い切って強いのも」との要望で追加。qwen3:14bよりさらに上位、じっくり考えさせたい質問向け | OpenAI公開のMoE(総20B、活性化パラメータは一部)。Q4相当で約14GB、CPU/GPU分散81%/19%。常に内部で推論過程を経るため簡単な質問でも実測約75秒(ロード24秒+生成27秒)。回答自体の質・構成は良好(推論過程と最終回答がAPIレスポンス上で構造化されて分離されている) |
| `Qwen2.5:3B-ollama-thirdwave`(2026-08-02追加) | `qwen2.5:3b` | 「即答してほしい」との要望で追加。雑談・簡単な質問向け | Q4で約2.2GBと小さく**4GB VRAMに100%乗り切る**。実測でロード込み4.5秒(「1+1は?」相当)。`qwen3:4b`も検討したが、`think:false`を送っても思考モードが無効化されず簡単な質問でも15秒以上かかったため不採用にした(thinkingモード自体を持たない旧世代のqwen2.5系を採用) |
| `Gemma3:27B-ollama-thirdwave`(2026-08-03追加) | `gemma3:27b` | 「回答時間5分程度まで待てるので、もっと重いのも」との要望で追加。gpt-oss:20bよりさらにじっくり考えさせたい質問向け | Q4で約17GB、CPU/GPU分散89%/11%。実RAM(14GB)+VRAM(4GB)を超えるためswapに大きくあふれる(実測swap使用量2.0GB→3.7GBまで増加・高止まり)が、実測約4分(234秒、内訳: ロード32秒+生成182秒)で応答完了することを確認。thinkingモードは持たない |

### 30B〜40B級(19GB超)は非現実的(2026-08-03、検証済み・不採用)

「もっと重たいのも」との要望で`qwen2.5:32b`(Q4で約19GB)を試したが、**実用に耐えないと判断し不採用**。
このラップトップはRAM 14GB+VRAM 4GBで合計18GB程度しかなく、19GBのモデルはロードしきれず
スワップ(ディスク退避、既定4GB)に大きくあふれる。実測でswap使用量が1.9GB→3.5GBまで増加し、
GPU使用率は0%(計算ではなくディスクI/O待ちで完全に詰まっている状態)で、**1文の簡単な質問ですら
19分近く待っても応答が返らず**、途中で強制終了した。`qwen2.5:32b`は`ollama rm`で削除済み。

一方、`gemma3:27b`(Q4で約17GB)は同様にswapへ大きくあふれるものの**約4分で応答が完了する**
ことを確認できた(上記表参照)。つまり境界線は「パラメータ数」ではなく**Q4ファイルサイズが
17GB程度までか、19GB以上か**にありそうだと判明した。19GB以上(`qwen2.5:32b`/`qwen3:32b`/
`deepseek-r1:32b`/`yi:34b`/`command-r:35b`はいずれもQ4で18.7〜20.2GB)は「遅くてもいい」という
前提でも実用時間内(数十分単位でも)に収まらない可能性が高く、システムRAMを大幅に増設しない
限り再検証しないこと。

**2026-08-03深夜追記: gemma3:27bの234秒という測定値は再現しなかった。** 同夜、
task-agent-daily-plan(夜間4時実行のバッチジョブ、待ち時間は許容できるという前提)の
主モデルにgemma3:27bを設定したが、その後改めてウォーム状態(ロード済み)で
「Reply with just: OK」程度の簡単な質問を投げたところ、**10分待っても応答が返らなかった**
(litellm経由・Ollama直叩き両方で確認)。ただしこの時本人が同時にOpenWebUI上でも
gemma3:27bを使っており、GPU推論ノード(1台・単一モデル同時実行が基本)上で
リクエストが競合していた可能性が高い。競合の無い状態での再検証はできていない。
安全側に倒し、task-agent-daily-planの既定モデルは一旦`gpt-oss:20b`に戻した
(`docker-compose.yml`のtask-agent-daily-plan、`DAILY_PLAN_LLM_MODEL`で上書き可)。
**gemma3:27bをバッチ処理等の本番用途に使う前に、GPU推論ノードが完全にアイドルな
状態(OpenWebUI等の他の利用が無い時間帯)で再度タイミングを実測すること。**

`Qwen2.5:7B-ollama-thirdwave`と同じく、これらのモデル宛のリクエストもtools/functionsを機械的に
stripし、日本語強制のsystem messageを挿入する(`strip_tools_ollama_gpu.py`の
`TARGET_MODELS`に追加済み)。fallbackも同じパターンで`gemini-2.5-flash-vertex`。

**OpenWebUIで回答が途中で止まる不具合の原因と修正(2026-08-02〜03)**: Ollamaはクライアントが
明示しない限り`num_ctx`(コンテキスト長)を既定値**4096**で動かす。モデル自体はqwen3で40960等
もっと長いコンテキストに対応しているのに、`ollama ps`のcontext_lengthで実測すると4096に
切り詰められていた。会話が長くなる/システムプロンプトが長いとこれをすぐ超え、生成が
途中で打ち切られる(エラーにはならず、finish_reasonが"stop"のまま短く終わる/文の途中で
切れるため気づきにくい)。litellmのリクエストのトップレベルに`num_ctx`を指定すると
実際に反映されることを実測確認したため、`strip_tools_ollama_gpu.py`のcallbackで
GPU推論ノードの全モデル(tool-calling専用のllama3-groq-tool-use:8b含む)に一律`num_ctx: 8192`を
自動挿入するようにした(呼び出し側が明示していない場合のみ)。4GB VRAMなので上げすぎると
メモリを圧迫する点に注意。8192でも会話が長くなると不足しうるので、再発するようならさらに
引き上げること。

**timeoutに関する注意(2026-08-02発見)**: `litellm_settings.request_timeout: 30`は
全モデル共通の既定値だが、`qwen3:14b`(実測約50秒)・`qwen2.5-coder:14b`(約53秒)・
`gpt-oss:20b`(約75秒)はこれを超えるため、各model_listエントリの`litellm_params.timeout`
で個別に上書きしている(90/90/150秒)。この上書きを忘れると、重いモデルは常にタイムアウトで
Geminiへ静かにフォールバックし続け、実際にはローカルモデルが一度も使われない状態になる。
新しく重いモデルを追加する際は必ず実測してtimeoutを設定すること。

## フォールバックの仕組み

`Qwen2.5:7B-ollama-thirdwave`はdeepseek-chatと全く同じパターンで組んである:
ラップトップがWindows起動中/シャットダウン中で`GPU_NODE_OLLAMA_URL`に到達できない場合、
litellmの`request_timeout: 30`・`num_retries: 1`設定によって短時間で失敗を検知し、
自動で`gemini-2.5-flash-vertex`にフォールバックする(呼び出し側は気にしなくてよい)。

執事bot(`server/.env`の`BUTLER_LLM_MODEL`)や手動実行(`ask.py`相当)で明示的に
`Qwen2.5:7B-ollama-thirdwave`を指定した場合にこのフォールバックが効く。

## tools付きリクエストの扱い(既知の制約)

qwen2.5:7b(量子化7B級)はOpenAI形式の`tools`/`functions`パラメータを渡されると、
実際には無関係なツールのJSONスキーマをそのまま出力してしまう不具合がある
(OpenWebUI・litellm自体のバグではなく、モデルの tool-calling 処理が弱いため)。
これを回避するため、`litellm/strip_tools_ollama_gpu.py`のcallbackで`Qwen2.5:7B-ollama-thirdwave`宛の
リクエストから`tools`/`tool_choice`/`functions`/`function_call`を機械的に除去している
(`config.yaml`の`litellm_settings.callbacks`で登録)。tool呼び出しが必要な用途では
`Qwen2.5:7B-ollama-thirdwave`ではなくdeepseek-chat/geminiを使うこと。

同じcallbackで、`Qwen2.5:7B-ollama-thirdwave`宛リクエストの先頭に「必ず日本語で答える」旨のsystem
messageも強制挿入している(qwenは中国語混在癖があるため、日本語指示だけでは
弱く、中国語での応答を明示的に禁止する強めの文言にしてある)。

## Web検索(全モデル共通、tool-callingに依存しない方式)

Gemini(Vertex AI)は`tools=[{"googleSearch": {}}]`(Grounding with Google Search)で
検索できるが、これはVertex AI固有の機能でOllama/qwenには無い。また
`GOOGLE_CSE_API_KEY`/`GOOGLE_CSE_ID`(Google Custom Search JSON API)は
プロジェクト側でAPI自体が無効化されたままで403になる(`ai/src/web_tools.py`の
コメント参照、解消するにはGoogle Cloud ConsoleでCustom Search APIを有効化する
必要があるが未対応)。

そこで`search-bridge`サービス(`ai/src/search_bridge.py`)を追加し、OpenWebUIの
「External Web Search」エンジンとして登録した。仕組み:

- OpenWebUIがユーザーのWeb Searchトグル操作時に`search-bridge`へPOSTする
  (`{query, count}` / `Authorization: Bearer $SEARCH_BRIDGE_TOKEN`)
- `search-bridge`は内部で`web_tools.web_search_structured()`を呼び、Gemini
  grounding経由で検索して`[{link, title, snippet}]`形式で返す
- OpenWebUI設定(`web.search.*`、DBの`config`テーブルに直接反映済み):
  `engine=external`, `external_web_search_url=http://search-bridge:8090/search`,
  `external_web_search_api_key=$SEARCH_BRIDGE_TOKEN`

この方式は**モデル自身のtool-calling判断に依存しない**(OpenWebUIがユーザー操作で
検索を実行し、結果を文脈として注入するだけ)。そのため`Qwen2.5:7B-ollama-thirdwave`のような
tool-callingが弱いモデルでも安全にWeb検索が使える。トークンは`server/.env`の
`SEARCH_BRIDGE_TOKEN`(git管理外)。

**task-agent/karakeep/OpenWebUIの`OLLAMA_BASE_URL`は意図的に変更していない** —
既存の常時稼働CPU Ollamaコンテナ(`ollama`)をそのまま安全網として残し、`Qwen2.5:7B-ollama-thirdwave`は
litellm経由でのみ使う「追加の高性能オプション」という位置づけにしている。dual bootで
ラップトップがLinuxを起動していない時間帯があるため、夜間バッチ(task-agentのタイマー等)
が直接GPUノードに依存すると起動していない時に失敗してしまうのを避けるため。

## 現実的にできること

実機はRTX3050Ti(VRAM 4GB)で、`plan/01_hardware.md`のVRAM目安表(8GB=7B(Q4)快適)には
届いていない。実際`qwen2.5:7b`(Q4)も`ollama ps`で47%/53% CPU/GPU分散になっており、
7B級モデルはVRAMからあふれてCPUオフロードが発生した状態で動いている(動作はするが
フル速度ではない)。それでも現状のCPU推論Ollama(3B級限定)よりは明確に強化されており、
Gemini/DeepSeekのフロンティア級には及ばないため、プライバシー重視やコストを気にせず
回したいタスクの選択肢という位置づけ。
