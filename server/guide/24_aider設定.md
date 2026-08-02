# aider設定(ローカルLLMをCLIコーディングエージェントとして使う)

Claude Codeのような「対話しながらファイルを編集・gitコミットしてくれるCLI」を、
litellm経由でGPU推論ノードのローカルモデル(qwen2.5-coder:14b)で使えるようにする。
Tailscale経由でSSH(Termix等)して`aider`と打つだけで、どのデバイスからでも使える。

## なぜdocker化しているか

母艦のシステムPython(3.14)が新しすぎて、aider-chatの依存パッケージ(numpy等)に
Python 3.14向けのwheelが無いバージョンが混ざっており、素の`pip install`/`pipx install`
だとソースビルドに失敗する。回避のため、Python 3.12の使い捨てコンテナで実行する
構成にした(`server/aider/Dockerfile`)。

## 構成

- `server/aider/Dockerfile`: `python:3.12-slim`ベースにaider-chat+gitを導入した
  イメージ(`aider-cli`)。ビルド: `cd server/aider && docker build -t aider-cli .`
- `server/aider/aider-wrapper.sh`: 実行ラッパー。`~/.local/bin/aider`からこのファイルへ
  シンボリックリンクを張ってあるので、PATHが通っていればどのディレクトリからでも
  `aider`とだけ打てば動く。やっていること:
  - litellmと同じdocker network(`server_default`)に参加させ、`http://litellm:4000/v1`
    (OPENAI_API_BASE)経由でGPU推論ノードのモデルを呼べるようにする
  - `server/.env`の`LITELLM_MASTER_KEY`を自動で読んでAPIキーとして渡す
  - 既定モデルは`openai/ollama-thirdwave-qwen2.5-coder:14b`(`AIDER_MODEL`環境変数で
    上書き可能。例: `AIDER_MODEL=ollama-thirdwave-qwen3:14b aider ...`)
  - カレントディレクトリを`/workspace`としてマウント(そのディレクトリのgitリポジトリを
    編集する想定)
  - `~/dotfiles/git/.gitconfig`を`/root/.gitconfig-host`としてマウントし、
    イメージ側の`/root/.gitconfig`から`include.path`で読み込む(直接`/root/.gitconfig`に
    マウントすると、Dockerfileで設定した`safe.directory`が上書きされて消えてしまうため)
  - コンテナはroot、マウントされた作業ディレクトリはホスト側のUID(1000)所有のため、
    gitの「dubious ownership」保護に引っかかってdiff/commitが失敗する。これを
    Dockerfile側で`git config --global --add safe.directory '*'`により回避済み

## 使い方

```bash
cd ~/dotfiles  # または好きなgitリポジトリのディレクトリ
aider --message "calc.pyのadd関数のバグを直して" calc.py
```

対話モードでそのまま`aider`とだけ打つことも可能(SSHのTTY越しなら`-it`が
自動的に付く、ラッパースクリプトがstdinのTTY判定で切り替えている)。

## 既知の制約

- ローカルモデル(qwen2.5-coder:14b、VRAM4GBでCPUオフロードあり)はClaude Codeより
  複雑な複数ファイル横断の変更には弱く、遅い。小さくスコープを絞った変更向け。
- 実際にバグ修正のテストを行い、ファイル編集・gitコミット(Co-authored-by付き)まで
  正常動作することを確認済み(2026-08-02)。

## 関連

- `guide/22_GPU推論ノード設定.md` — GPU推論ノード・litellm設定本体
- `plan/19_ollama-tool-router.md` — ローカルモデル運用の経緯
