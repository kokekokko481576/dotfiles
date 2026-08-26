// JASNAOE 講演論文集フォーマット（非公式 Typst 版）
//
// 元ネタ: latex/JASNAOE_format_for_Overleaf_ver2.0.0/main.tex（非公式 LaTeX 版）
// 執筆要領: https://www.jasnaoe.or.jp/lecture/2025aut/thesis.html?id=preparation
//           https://www.jasnaoe.or.jp/lecture/dl_lec/JASNAOE-ProcJP.20240809.pdf
//
// 参考文献の引用スタイルは元の LaTeX 版（上付き数字 + 片括弧）を厳密には
// 再現していません（Typst 標準の "ieee" スタイル = [1] 形式で近似しています）。
// 提出前に学会側の最新の執筆要領と見比べて確認してください。

#let jasnaoe(
  title: "",
  title-en: none,
  authors: (),
  abstract: none,
  bib-file: none,
  body,
) = {
  set document(title: title)

  set page(
    paper: "a4",
    margin: (top: 25mm, bottom: 22mm, left: 17mm, right: 17mm),
    numbering: none,
  )

  // 本文フォント: 欧文 Times New Roman / 和文 Hiragino Mincho（Windows/Linux では Noto Serif CJK JP にフォールバック）
  set text(
    font: ("Times New Roman", "Hiragino Mincho ProN", "Noto Serif CJK JP"),
    size: 9pt,
    lang: "ja",
  )
  set par(justify: true, leading: 0.75em)

  // 見出しフォント: 欧文 Arial / 和文 Hiragino Kaku Gothic（サンセリフ）
  let heading-font = ("Arial", "Hiragino Kaku Gothic ProN", "Noto Sans CJK JP")

  set heading(numbering: "1.1.1")

  // section: 中央揃え、10pt サンセリフ
  show heading.where(level: 1): it => {
    set align(center)
    set text(font: heading-font, size: 10pt)
    block(above: 1.2em, below: 1em)[
      #if it.numbering != none [
        #counter(heading).display(it.numbering) #h(0.5em)
      ]
      #it.body
    ]
  }

  // subsection: 左揃え、本文サイズのサンセリフ
  show heading.where(level: 2): it => {
    set text(font: heading-font, size: 9pt)
    block(above: 0.8em, below: 0.5em)[
      #if it.numbering != none [
        #counter(heading).display(it.numbering) #h(0.4em)
      ]
      #it.body
    ]
  }

  // subsubsection: 左揃え、本文サイズのサンセリフ（少し小さめの余白）
  show heading.where(level: 3): it => {
    set text(font: heading-font, size: 9pt)
    block(above: 0.6em, below: 0.4em)[
      #if it.numbering != none [
        #counter(heading).display(it.numbering) #h(0.4em)
      ]
      #it.body
    ]
  }

  // 図: キャプションは図の下、"Fig." 表記
  show figure.where(kind: image): set figure(supplement: "Fig.")
  // 表: キャプションは表の上、"Table." 表記
  show figure.where(kind: table): set figure(supplement: "Table.")
  show figure.where(kind: table): set figure.caption(position: top)

  show figure.caption: it => {
    set text(size: 8pt)
    it
  }

  // 参考文献の引用は角括弧の数字（[1] 形式）で近似
  set cite(style: "ieee")

  // ---------------- タイトルブロック（段組みなしで全幅表示） ----------------
  align(center)[
    #block(below: 0.5em)[
      #set text(font: heading-font, size: 14pt, weight: "bold")
      #title
    ]
    #if title-en != none [
      #block(below: 0.8em)[
        #set text(font: heading-font, size: 11pt, weight: "bold")
        #title-en
      ]
    ]
    #block(below: 1.5em)[
      #set text(size: 10pt)
      #{
        authors
          .map(a => {
            let affil = a.at("affiliation", default: none)
            if affil != none [#a.name#super[#affil]] else [#a.name]
          })
          .join("，")
      }
    ]
  ]

  if abstract != none {
    block(below: 1.5em)[
      #set text(size: 9pt)
      #abstract
    ]
  }

  // ---------------- 本文（2段組み、段間 12mm） ----------------
  columns(2, gutter: 12mm)[
    #body

    #if bib-file != none {
      heading(level: 1, numbering: none)[参　考　文　献]
      bibliography(bib-file, title: none, style: "ieee")
    }
  ]
}
