# dotfiles

作業環境を再現するための設定ファイル（dotfiles）リポジトリです。
PCごとの差異を吸収しつつ、必要な設定を選んでインストールできる設計になっています。

## 概要

このリポジトリには、主に以下のツールの設定ファイルが含まれています。

- **Zsh**: Prezto + Powerlevel10k をベースにした最強のシェル環境
- **Neovim**: Luaベースのモダンな設定（LazyVimライクな構成）
- **VSCode**: `settings.json`, スニペット, 拡張機能リスト
- **LaTeX**: `.latexmkrc` などのビルド設定
- **Typst**: JASNAOE講演論文集フォーマットのテンプレート一式（`typst/`）
- **Git**: 基本的なエイリアスとユーザー設定
- **ROS 2**: 環境構築・移行用のスクリプトとパッケージリスト

## 🚀 セットアップ

### 1. リポジトリのクローン

```bash
git clone https://github.com/kokekokko481576/dotfiles.git ~/dotfiles
cd ~/dotfiles
```

### 2. インストール（対話形式）

以下のコマンドを実行するとメニューが表示され、インストールしたいコンポーネントを選べます。

```bash
./install.sh
```

**メニュー例:**
1. **Recommended**: 全ての設定（Zsh, Neovim, VSCode, tmux, Mozc, Git, Typst）をインストール
2. **Custom**: ひとつずつ選んでインストール
3. **Zsh only**: シェル環境のみ構築
4. **Neovim only**: エディタ設定のみリンク
5. **VSCode only**: 設定同期と拡張機能のインストール
6. **tmux only**: ターミナルマルチプレクサ設定のみ
7. **Git only**: Git設定のみリンク
8. **Typst only**: Typst環境（コンパイラ・LSP）のみインストール

※ 既存の設定ファイルがある場合は、自動的に `.bak` としてバックアップが作成されます。

### 3. 非対話・確認モード(通常のUbuntu PC用 / 自宅サーバー復旧用)

どちらも `--dry-run` で「何をするか」だけ表示でき(何も変更しません)、何度実行しても同じ結果になります。

```bash
# 通常のUbuntu PC(サーバー設定は含まない)
bash scripts/setup_pc.sh --dry-run            # 確認
bash scripts/setup_pc.sh --yes                # 確認なしで全部入れる / --only zsh,git で一部だけ

# 自宅サーバー(kokko-server-pavilion)をOS初期化後に復帰させる
bash scripts/setup_server_recover.sh --dry-run
bash scripts/setup_server_recover.sh          # Docker/Tailscale/ufw/systemd/wani等。--only / --skip / --list あり
```

サーバー復旧は秘密情報(`server/.env`・APIキー・resticパスワード・Tailscaleログイン)をリポジトリに持ちません。
本人の手作業は実行の最後に一覧表示されます。手順書: [`server/guide/25_サーバー復旧手順.md`](server/guide/25_サーバー復旧手順.md)。
タッチディスプレイ(ダッシュボード・夜間消灯)は [`server/guide/26_タッチディスプレイ.md`](server/guide/26_タッチディスプレイ.md)。

## 🤖 ROS 2 環境のセットアップ

ROS 2 (Humble) 環境の構築や、別のPCへの移行には専用のスクリプトを使用します。

```bash
# 新しいPCで実行：ROS環境のインストールとワークスペースの復元
./scripts/ros/install_env.sh
```

※ 移行元のPCで準備をする場合は `./scripts/ros/prepare_transfer.sh` を使用します。

## 🔄 環境の同期（Update）

現在のPCの設定をリポジトリに取り込みたい（dotfilesを更新したい）場合は、以下のスクリプトを使用します。

```bash
./update_repo.sh
```

これにより、以下の処理が行われます：
- VSCodeの `settings.json`, `snippets` のコピー
- VSCode拡張機能リスト (`vscode/extensions.txt`) の更新
- Neovim設定のバックアップ

その後、変更内容を確認して Git にコミットしてください。

## 📂 ディレクトリ構成

```text
~/dotfiles/
├── install.sh             # メインインストーラー(対話)
├── update_repo.sh         # 設定吸い出しスクリプト
├── lib/
│   └── utils.sh           # 共通ユーティリティ関数
├── scripts/               # 各種セットアップスクリプト
│   ├── setup_zsh.sh
│   ├── setup_neovim.sh
│   ├── setup_vscode.sh
│   ├── setup_tmux.sh
│   ├── setup_mozc.sh
│   ├── setup_git.sh
│   └── ros/               # ROS環境構築用
│       ├── install_env.sh
│       ├── prepare_transfer.sh
│       ├── apt_packages.txt
│       └── python_packages.txt
├── zsh/                   # Zsh設定（分割管理）
│   ├── .zshrc             # エントリーポイント
│   ├── aliases.zsh
│   ├── exports.zsh
│   ├── ros.zsh
│   └── google_cloud.zsh
├── tmux/                  # tmux設定
│   └── .tmux.conf
├── git/                   # Git設定
│   └── .gitconfig
├── config/                # ~/.config/ へのリンク元
│   ├── nvim/
│   ├── mozc/
│   └── dconf/             # GNOME設定など
├── vscode/                # VSCode設定
│   ├── settings.json
│   ├── snippets/
│   └── extensions.txt
├── latex/                 # LaTeX設定
│   └── .latexmkrc
└── typst/                 # Typst設定・テンプレート
    ├── README.md
    └── jasnaoe/            # JASNAOE講演論文集フォーマット（Typst版）
```

## 📝 その他

- **PC固有設定**: `~/.zshrc.local` を作成すると、git管理外でそのPC固有の設定を追加できます。