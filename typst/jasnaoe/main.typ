// JASNAOE 講演論文集 サンプル原稿（Typst 版）
//
// コンパイル: typst compile main.typ
// 監視（保存するたびに自動コンパイル）: typst watch main.typ

#import "template.typ": jasnaoe

#show: jasnaoe.with(
  title: "タイトルをここに書く",
  title-en: "Title in English",
  authors: (
    (name: "山田太郎", affiliation: "1"),
    (name: "鈴木花子", affiliation: "2"),
  ),
  abstract: none,
  bib-file: "reference.bib",
)

= 緒　言

リファレンスのテスト@Arii2002.

- 複数のリファレンス@murakami2007 @Kume2015
- 日本語 article @murakami2007 @Ootake2007, inproceedings @Kitagawa2015jp, book @Inoue2011JP
- 英文の article @Zhang2011, inproceedings @Nishikawa2020

== 緒言をどう書いたらわからない人への TIPS

諸論の構成はだいたいどの論文でも同じ．以下の骨組みに自分の研究を流し込めばいい．

- 研究の新規性と貢献
- 研究の目的
- 課題への解決のアプローチ
- 先行研究の課題と問題点
- 関連する先行研究

=== 新規性と貢献

自分の研究の肝，推しポイントはなんなのか．

= 計算手法

セクションのテスト．図を参照するときは @fig:coordinate．

#figure(
  image("noberth_coordinate.pdf", width: 100%),
  caption: [Caption example. Minna daisuki na zahyou no figure.],
) <fig:coordinate>

== 解析手法

サブセクションのテスト．

=== subsub セクション

subsub セクションは，タイトルの番号に section, subsection の番号が入らない．

== 計算条件

計算条件を @tab:parameter に示す．

#figure(
  table(
    columns: 3,
    align: center,
    stroke: none,
    table.hline(stroke: 0.8pt),
    [Parameter], table.cell(colspan: 2)[Value],
    table.hline(stroke: 0.5pt),
    [], [Model], [Full],
    [$U$ (m/s)], [1.0], [3.89],
    [$L$ (m)], [0.08], [4.0],
    [$Re$], [$7.0 times 10^4$], [$1.3 times 10^7$],
    [Rudder Angle (deg.)], table.cell(colspan: 2)[$-180 tilde delta tilde 180$],
    [Turbulence Model], table.cell(colspan: 2)[SST $K$-$omega$],
    table.hline(stroke: 0.8pt),
  ),
  caption: [Parameter of computation. You are recommended to write a proper caption which can appropriately explain what you want to tell to the reader.],
) <tab:parameter>

= 数式

`cases` に相当する場合分け．

$
a = cases(
  b,
  c,
  d\, .
)
$

長い数式は改行できる．

$
a = & min max (b + c + d + e + f \
   & + g + h + dots.c)
$

= 結　言

結言である．

#heading(numbering: none)[謝　　　辞]

本研究はの....
