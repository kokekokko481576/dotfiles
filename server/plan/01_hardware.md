# ハードウェア仕様

## 現サーバー（常時稼働機）

| 項目 | 仕様 |
|-----|------|
| CPU | Intel Core i7-7700T @ 2.90GHz（4コア/8スレッド、TDP 35W）|
| RAM | 7.1 GB |
| ストレージ① | /dev/sda 119 GB（システム、Ubuntu 26.04 LTS）|
| ストレージ② | /dev/sdb 1.8 TB（データ用、マウント先は要設定）|
| GPU | なし |
| OS | Ubuntu 26.04 LTS (resolute) |

**注意（2026-07-05判明）**: このマシンはヘッドレスのサーバー専用機ではなく、GNOMEデスクトップ・
ブラウザ(Vivaldi)・Claude Codeセッション等を通じて**本人が日常のPCとして使用中**でもある。
下記のRAM見積もりはDockerサービス分のみで、デスクトップ利用分（数百MB〜数GB規模になりうる）は
含まれていない点に注意。詳細・実測値は`plan/09_improvements.md`セクション1.1、
GUI活用の観点は`plan/10_dashboard-voice.md`参照。

### RAM 制約メモ

ローカル LLM を現サーバーで動かす場合の現実的な上限：
- **Phi-3 mini (3.8B)** Q4量子化：約 2.5 GB → 動作可
- **Llama 3.2 3B** Q4量子化：約 2.0 GB → 動作可
- **7B モデル** Q4量子化：約 4.5 GB + OS で限界 → 非推奨
- **13B 以上**：不可

Phase 1 では Gemini API を使い、ローカル推論は Phase 2 以降（GPU PC）に委ねる。

### ストレージレイアウト（予定）

```
/dev/sda2  116 GB  システム領域（/ マウント済み）
/dev/sdb   1.8 TB  データ領域
  └── /mnt/data/
        ├── photos/        # 写真・動画
        ├── documents/     # ドキュメント類
        ├── shared/        # 外部共有用（限定リンク対象）
        └── backup/        # バックアップ受け口
```

## GPU推論ノード（2026-07-27〜導入）

自作PCではなく、既存のRTX3050Ti搭載ラップトップをdual boot化して転用することにした
（詳細・セットアップ手順: `guide/22_GPU推論ノード設定.md`）。

**2026-08-01訂正**: 導入時のdocsは「RTX3060Ti（VRAM 8GB）」と誤記していたが、実機
（`kokko-rm7c-r35t`）で`nvidia-smi`確認したところ実際はRTX3050Ti Laptop GPU（VRAM 4GB）
だった。既に運用中の`qwen2.5:7b`(Q4)も`ollama ps`で47%/53% CPU/GPU分散になっており、
VRAMに収まりきっていない。`plan/19_ollama-tool-router.md`の二段構成検討にはこの実VRAM(4GB)を
前提にすること。

| 項目 | 状況 |
|-----|------|
| 役割 | 私物ラップトップ 兼 推論サーバー（Linux起動時のみ、常時稼働ではない）|
| GPU | RTX3050Ti Laptop GPU（VRAM 4GB）|
| OS | dual boot（Windows + Ubuntu）。ゲーム等GPUフル稼働時はWindows、推論用途で
      使う時はLinux、という運用 |
| 電源事情 | ACアダプタの供給を上回る負荷（ゲーム等）が続くとバッテリーが減っていく機体。
      アイドル〜軽負荷（LLM推論のバースト程度）なら繋ぎっぱなしで問題ないことを確認済み。
      Wake-on-LAN等の遠隔起動は電源事情への追加負荷を避けるため見送り
      （`plan/09_improvements.md`参照）|

### GPU VRAM とモデルサイズの目安

| VRAM | 快適に動くモデル |
|------|----------------|
| 8 GB | 7B (Q4) |
| 12 GB | 13B (Q4) / 7B (Q8) |
| 16 GB | 13B (Q8) / 34B (Q4) |
| 24 GB | 70B (Q4) |

## ロボット本体（将来）

- 構成：完全自作、詳細未定
- 通信：Wi-Fi 経由（ROS2 over LAN）を第一候補
- フォールバック：ESP32/Arduino でシリアル受信 → コマンドデコード
- 詳細は `06_robot.md` 参照
