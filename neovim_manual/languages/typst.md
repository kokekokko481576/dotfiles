# 📜 Typst：爆速コンパイルの新しい執筆環境

このドキュメントでは、このNeoVim環境に搭載されたTypst執筆環境について説明するよ！
LaTeXと違って`typst`自体がコンパイラなので、`latexmk`や`.bst`みたいな面倒な仕組みなしで、爆速にコンパイルできるんだ。

## セットアップの全体像

| 目的 | 使ってるツール |
| :--- | :--- |
| 📜 **文書のコンパイル** | `typst` (CLI) |
| 🤖 **コード補完 / エラーチェック** | `tinymist` (LSP) |
| ✨ **自動コンパイル＆プレビュー** | `typst-preview.nvim`（ブラウザでライブプレビュー） |
| 🎨 **シンタックスハイライト** | `typst.vim` |

- **`typst`**: `./scripts/setup_typst.sh`（`install.sh` の "Typst only" からも実行可）でインストールされるコンパイラ本体。
- **`tinymist`**: Typst公式のLSP。`typst.lua`（`after/ftplugin/typst.lua`）が`tinymist`コマンドを見つけたら自動でアタッチしてくれる。
- **`typst-preview.nvim`**: `typst watch`相当のライブプレビューをブラウザで表示してくれるプラグイン。zathuraのようなPDFビューアは不要。

## 使い方

1. `.typ`ファイルを開いたら、ノーマルモードで **`<leader>lc`** （スペースキーに続けて`l`、`c`）を押す。
2. ブラウザでライブプレビューが立ち上がる。
3. あとは編集して保存するだけで、プレビューがリアルタイムに更新されていくよ！
4. 止めたくなったら **`<leader>lk`** を押してね。

## テンプレート

日本船舶海洋工学会（JASNAOE）講演論文集フォーマットのテンプレートを`~/dotfiles/typst/jasnaoe/`に置いてあるよ。

```bash
cp -r ~/dotfiles/typst/jasnaoe ~/path/to/your/paper
cd ~/path/to/your/paper
typst watch main.typ
```

- `template.typ`: レイアウト定義（2段組み、余白、フォント、見出し・図表キャプションのスタイルなど）
- `main.typ`: サンプル原稿（このファイルを書き換えて使う）
- `reference.bib`: 参考文献データベース（LaTeX版と共通、Typstは`.bib`をそのまま読める）

詳しくは`typst/README.md`を見てね。

## ⚠️ 注意点

- 参考文献の引用スタイルは学会指定の書式（上付き数字＋片括弧）を厳密には再現していないよ（`ieee`スタイルの`[1]`形式で近似）。提出前に最新の執筆要領と見比べてね。
- `tinymist`が入ってなくても補完が効かないだけで、コンパイル自体はできるから安心して。
