# File Browser設定(スマホからのファイル閲覧・編集)

スマホからサーバー(`/mnt/data`配下)のファイルをブラウザだけで閲覧・編集できる
Web UI。Sambaと違いファイルマネージャアプリのインストールが不要で、URLを
開くだけで使える。

## 採用イメージについて

元祖`filebrowser/filebrowser`は2026-09-01にアーカイブされ、以降リリース・
セキュリティ修正が行われなくなることが公式にアナウンス済み(開発者不足による
プロジェクト終了)。そのため、アクティブにメンテナンスされているfork
`gtsteffaniak/filebrowser`(通称 **FileBrowser Quantum**、Dockerイメージは
`gtstef/filebrowser`)を採用している。

## 構成

- `server/filebrowser/config.yaml`: 設定ファイル(git管理)。`sources`は`server:`の
  下にネストする必要がある点に注意(トップレベルに書くとバリデーションエラーになる)。
- `docker-compose.yml`の`filebrowser`サービス:
  - `/mnt/data`を`/folder`としてコンテナに読み書き可能でマウント
  - 設定ファイルは`./filebrowser/config.yaml`を`/config/config.yaml`にread-onlyで
    マウントし、`FILEBROWSER_CONFIG`環境変数で明示的に指定
  - db/キャッシュは名前付きボリューム`filebrowser-data`に永続化
- コンテナは非rootユーザー(uid/gid 1000)で動くため、ボリュームの所有権が
  root(dockerのデフォルト作成)のままだとcacheディレクトリ作成に失敗する。
  初回セットアップ時に`docker run --rm -v filebrowser-data:/data alpine chown -R 1000:1000 /data`
  のような形で所有権を1000:1000に合わせる必要がある(このリポジトリの母艦では
  対応済み)。

## アクセス・初期ログイン

`http://kokko-server-pavilion:8081`

初回起動時、ログには以下が出る:
```
[INFO ] Resetting admin user to default username and password.
```
**`admin`/`admin`でログイン後、必ずパスワードを変更すること。** ufwの既定方針
(tailscale0以外は着信拒否)により母艦の他ポートと同様tailscale経由でのみ
到達可能だが、パスワードは変更しておくこと。

## 注意

- `/mnt/data`をまるごと`/folder`として公開しているため、Immichの写真データや
  バックアップ等も含めてFile Browser経由で閲覧・編集・削除ができてしまう。
  誤操作に注意(単一ユーザー運用前提の設計)。
