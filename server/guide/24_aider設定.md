# aider設定(ローカルLLMをCLIコーディングエージェントとして使う)

Claude Codeのような「対話しながらファイルを編集・gitコミットしてくれるCLI」を、
litellm経由でGPU推論ノードのローカルモデル(qwen2.5-coder:14b)で使えるようにする。
母艦にSSHしなくても、tailscale内の他デバイス上で直接`aider`を実行できる
(litellmをtailscale IPで直接公開しているため)。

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
  - `http://100.95.62.66:4000/v1`(母艦のtailscale IP、`LITELLM_URL`環境変数で上書き可)
    経由でlitellmを直接叩く。母艦上でもtailscale内の他デバイス上でも同じ設定で動く
    (docker networkへの参加は不要。母艦自身で動かす場合も同じtailscale IP経由になる)
  - `LITELLM_MASTER_KEY`は環境変数で既に渡されていればそれを使い、無ければ
    `~/dotfiles/server/.env`から読む(母艦以外のデバイスでdotfiles一式が無い場合は、
    シェルの起動ファイル等で`export LITELLM_MASTER_KEY=...`しておく)
  - 既定モデルは`openai/Qwen2.5-Coder:14B-ollama-thirdwave`(`AIDER_MODEL`環境変数で
    上書き可能。例: `AIDER_MODEL=Qwen3:14B-ollama-thirdwave aider ...`)
  - カレントディレクトリを`/workspace`としてマウント(そのディレクトリのgitリポジトリを
    編集する想定)
  - `~/dotfiles/git/.gitconfig`(無ければ`~/.gitconfig`)を`/root/.gitconfig-host`として
    マウントし、イメージ側の`/root/.gitconfig`から`include.path`で読み込む(直接
    `/root/.gitconfig`にマウントすると、Dockerfileで設定した`safe.directory`が
    上書きされて消えてしまうため)
  - コンテナはroot、マウントされた作業ディレクトリはホスト側のUID(1000)所有のため、
    gitの「dubious ownership」保護に引っかかってdiff/commitが失敗する。これを
    Dockerfile側で`git config --global --add safe.directory '*'`により回避済み
- 他デバイス(母艦以外)でaiderを使うには、そのデバイスにもDockerと
  `aider-cli`イメージ(`server/aider/Dockerfile`をそのデバイス上でビルド)、
  および`aider-wrapper.sh`(または`~/.local/bin/aider`シンボリックリンク)が必要。
  dotfilesをそのデバイスにもcloneしていればそのまま使える。
- `server/aider/setup.sh`: 上記の手動セットアップ(イメージビルド・シンボリックリンク・
  `LITELLM_MASTER_KEY`の用意)を1コマンドにまとめたスクリプト。**鍵は絶対に
  このリポジトリにコミットしない**方針のため、鍵の入手は次の優先順で自動化している:
  1. 環境変数`LITELLM_MASTER_KEY`に既にあればそれを使う
  2. このデバイスが母艦自身で`server/.env`を持っていればそれを使う
  3. どちらも無ければ母艦(`kokko-server-pavilion`、名前解決に失敗する場合は
     tailscale IP `100.95.62.66`にフォールバック)へSSHし、`server/.env`から
     鍵を取得して`~/.config/aider-cli/env`(このデバイスのローカル、git管理外、
     `chmod 600`)に保存する
  4. SSHが通らない場合は何もせず、手動設定の案内を出すだけ(対話入力はさせない)
  
  他デバイスでの使い方:
  ```bash
  git clone git@github.com:kokekokko481576/dotfiles.git ~/dotfiles
  bash ~/dotfiles/server/aider/setup.sh
  ```
  (このデバイスから母艦へのSSH鍵認証が事前に必要)

## litellmをtailscale IPで直接公開している

`docker-compose.yml`のlitellmサービスに`ports: - "100.95.62.66:4000:4000"`を追加して
公開した。tailscaleのIPアドレスに明示的にbindすることで、tailscale以外からは
到達できないようにしている(実測でLAN側IPからは接続不可、tailscale側IPからは
到達可能なことを確認済み)。

**訂正(2026-08-02)**: 導入時、この変更をDocker/ufwの既知の落とし穴
(`DOCKER-USER`チェーンが空だとufwのdefault denyを素通りする問題)への対策として
説明していたが、これは誤りだった。`docker info`で確認したところこのサーバーは
`EnableUserlandProxy: true`で動いており、`docker-proxy`プロセスが実際にホストの
ポートをlistenする方式のため、公開ポートへの接続は通常のINPUT chainに乗り、
ufwの制御下に正しく入る(`plan/08_security.md`に2026-07-05時点の同じ調査結果が
既に記録されていた)。つまり素朴に`0.0.0.0`で公開していても、ufwの
「tailscale0以外は`ALLOW`ルールが無い限りdeny」という既定方針により元々
到達不可だったので、tailscale IPへの明示bindは実際には脆弱性の修正ではなく
念のための多重防御(かつtailscale IPが変わると即座に到達不能になるという
新たな脆弱性を負っている点は留意)。他サービス(OpenWebUI/Navidrome/Immich/Kuma等)
についても同様にufwで既に保護されていることを確認済み(このファイル下部、
または別途セキュリティ確認の記録参照)。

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
