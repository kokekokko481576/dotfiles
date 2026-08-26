# Typst 環境

`latex/`ディレクトリのLaTeXテンプレート（JASNAOE講演論文集フォーマット）をもとにした、非公式のTypst版テンプレートです。

## セットアップ

```bash
./scripts/setup_typst.sh
# または ./install.sh の "8) Typst only" / Recommended から
```

`typst`（コンパイラ本体）と`tinymist`（LSP）をHomebrew（macOS）/ apt / cargo のいずれかでインストールします。
VSCode / Neovim のエディタ連携は、それぞれ`./scripts/setup_vscode.sh` / `./scripts/setup_neovim.sh`を実行すると自動で反映されます（拡張機能・プラグイン設定に含めてあります）。

- VSCode: `tinymist`拡張機能（LSP・プレビュー・PDFエクスポートが全部入り）
- Neovim: `typst.vim`（シンタックスハイライト）+ `typst-preview.nvim`（ブラウザでライブプレビュー）+ `tinymist`（LSP、入っていれば自動アタッチ）。`<leader>lc`でプレビュー開始、`<leader>lk`で停止（LaTeXと同じキーマップ）。

## テンプレートの使い方

`typst/jasnaoe/`を書きたい論文のディレクトリにコピーして使います（このリポジトリ内で直接書き進める想定ではありません）。

```bash
cp -r typst/jasnaoe ~/path/to/your/paper
cd ~/path/to/your/paper
typst watch main.typ   # 保存するたびに自動でPDFを更新
```

### ファイル構成

| ファイル | 役割 |
| :--- | :--- |
| `jasnaoe/template.typ` | レイアウト定義（A4・2段組み・余白・フォント・見出し/図表キャプションのスタイル） |
| `jasnaoe/main.typ` | サンプル原稿。ここを書き換えて自分の論文にする |
| `jasnaoe/reference.bib` | 参考文献データベース（`latex/`版と共通の`.bib`ファイル。Typstは`.bib`をそのまま読み込める） |
| `jasnaoe/noberth_coordinate.pdf` | サンプル図（`main.typ`の図表示例で使用） |

## 元ネタ・参考

- LaTeX版テンプレート: `latex/JASNAOE_format_for_Overleaf_ver2.0.0/`
- 学会の執筆要領ページ: https://www.jasnaoe.or.jp/lecture/2025aut/thesis.html?id=preparation
  （このページから講演論文執筆要領PDF・Wordテンプレートへのリンクがある）

## 既知の制限（LaTeX版との差分）

- **参考文献の引用スタイル**: LaTeX版は`unsrtJASNAOE.bst`で上付き数字＋片括弧（`1)`のような）スタイルを自前実装しているが、Typstにはこの粒度のカスタムができる標準機能がないため、標準の`ieee`スタイル（`[1]`形式）で近似している。学会指定書式に厳密に合わせたい場合はCSLファイルを自作する必要がある。
- `reference.bib`内の一部エントリ（例: `murakami2007`）は著者区切りが`and`ではなく`、`になっており、BibTeXとしてはそのままでも動くがTypst側では著者名が正しく分割されない場合がある。気になる場合は`and`区切りに直すこと。
