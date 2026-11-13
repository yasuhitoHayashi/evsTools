# GitHubへの引き渡し

2026-11-13に `yasuhitoHayashi/evsTools` をPrivateで作成し、ローカルのmainを送信しました。

リポジトリ: https://github.com/yasuhitoHayashi/evsTools
配布先: https://github.com/yasuhitoHayashi/evsTools/releases

以下は、別の送信先へ移す場合や、今後の更新時の手順です。

## 送信前に決めること

- 所有者（個人アカウント／組織）とリポジトリ名。推奨名は `evsTools`。
- 公開範囲。初回はPrivateを推奨します。
- 既存リポジトリを使う場合はURLと、既存履歴をどう取り込むか。

GitHubで空のリポジトリを作成する場合は、READMEやライセンスを自動生成しないでください。ローカルの初回コミットを使用します。送信先を確定した後にremoteを追加し、mainをpushします。既存リポジトリの履歴を上書きするforce pushは使用しません。

## 配布アセット

大きな依存アーカイブとインストール済み環境はGitに入れません。配布候補は `distribution-assets.json` の2つのZIPです。各ZIPのSHA256も添付し、GitHub Releases等の配布先と版を対応させます。元のSDKやツールの表示・条件は `THIRD_PARTY_NOTICES.md` を参照してください。

- Windows配布ZIP：アプリとWindows依存アセットを含み、展開して `Setup-Windows.cmd` から使用できます。
- MacアセットZIP：micromamba、元パッケージのライセンス・情報、固定Python wheels。アプリのソースはGitから取得します。Vimba X本体は別導入です。

ソースのみ取得したときは `scripts/restore_assets.py` に対応ZIPを渡します。ZIP全体と必要ファイルのSHA256を確認してから、宣言された依存ファイルだけを復元します。アプリの設定や記録はコピーしません。

## 更新時の確認

1. 変更に応じたテストを実行する。
2. `git status` と差分を確認し、`python3 scripts/check_repository.py` で管理対象を点検する。
3. `config.yaml`、records、ログ、専用環境、移行バックアップが管理対象にないことを確認する。
4. 依存アセットを更新したら `distribution-assets.json` のZIPと各ファイルのハッシュも更新する。
5. ソースのコミットと配布ZIPの対応をリリース説明に残す。

秘密情報点検は既知のパターンと除外対象の確認です。すべての機密情報を自動で判断するものではありません。
