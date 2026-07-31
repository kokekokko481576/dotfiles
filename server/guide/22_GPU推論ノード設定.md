# GPU推論ノード設定(RTX3060Ti dual bootラップトップ)

母艦(kokko-server-pavilion)はGPU無しでCPU推論のみ(`plan/01_hardware.md`)。
自室にあるRTX3060Ti搭載ラップトップをdual boot化し、Linux起動時だけOllamaのGPU推論を
受け持たせる「計算担当」ノードにする(`plan/04_ai-butler.md` Phase 2)。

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

`server/litellm/config.yaml`の`ollama-gpu`モデルが、ラップトップ側でpullしたモデルと
一致しているか確認(既定は`ollama/qwen2.5:7b`で揃えてある。別モデルにした場合は
`model: ollama/<モデル名>`を書き換える)。

反映:

```bash
cd ~/dotfiles/server
docker compose up -d litellm
```

### 3. 疎通確認

```bash
# 母艦から直接
curl http://<ラップトップのtailscale名>:11434/api/tags

# litellm経由(OpenWebUIのモデル一覧に "ollama-gpu" が出ていれば登録済み)
```

OpenWebUIは既にlitellmをconnection登録済みのため、`ollama-gpu`は追加設定なしで
モデル選択ドロップダウンに自動的に出てくる。

## フォールバックの仕組み

`ollama-gpu`はdeepseek-chatと全く同じパターンで組んである:
ラップトップがWindows起動中/シャットダウン中で`GPU_NODE_OLLAMA_URL`に到達できない場合、
litellmの`request_timeout: 30`・`num_retries: 1`設定によって短時間で失敗を検知し、
自動で`gemini-2.5-flash-vertex`にフォールバックする(呼び出し側は気にしなくてよい)。

執事bot(`server/.env`の`BUTLER_LLM_MODEL`)や手動実行(`ask.py`相当)で明示的に
`ollama-gpu`を指定した場合にこのフォールバックが効く。

## tools付きリクエストの扱い(既知の制約)

qwen2.5:7b(量子化7B級)はOpenAI形式の`tools`/`functions`パラメータを渡されると、
実際には無関係なツールのJSONスキーマをそのまま出力してしまう不具合がある
(OpenWebUI・litellm自体のバグではなく、モデルの tool-calling 処理が弱いため)。
これを回避するため、`litellm/strip_tools_ollama_gpu.py`のcallbackで`ollama-gpu`宛の
リクエストから`tools`/`tool_choice`/`functions`/`function_call`を機械的に除去している
(`config.yaml`の`litellm_settings.callbacks`で登録)。tool呼び出しが必要な用途では
`ollama-gpu`ではなくdeepseek-chat/geminiを使うこと。

**task-agent/karakeep/OpenWebUIの`OLLAMA_BASE_URL`は意図的に変更していない** —
既存の常時稼働CPU Ollamaコンテナ(`ollama`)をそのまま安全網として残し、`ollama-gpu`は
litellm経由でのみ使う「追加の高性能オプション」という位置づけにしている。dual bootで
ラップトップがLinuxを起動していない時間帯があるため、夜間バッチ(task-agentのタイマー等)
が直接GPUノードに依存すると起動していない時に失敗してしまうのを避けるため。

## 現実的にできること

RTX3060Ti(8GB VRAM)は7B級のQ4/Q5量子化モデルが快適に動く帯(`plan/01_hardware.md`の
VRAM目安表参照)。現状のCPU推論Ollama(3B級限定)より明確に強化されるが、
Gemini/DeepSeekのフロンティア級には及ばないため、プライバシー重視やコストを気にせず
回したいタスクの選択肢という位置づけ。
