# evsTools

[GitHubリポジトリ（非公開）](https://github.com/yasuhitoHayashi/evsTools) · [配布用ZIP / Releases](https://github.com/yasuhitoHayashi/evsTools/releases)

EVS（イベントカメラ）とAllied Visionのフレームカメラを使う、撮影・録画・再生・同期検証用のローカルアプリです。macOS Apple SiliconとWindows 11 x64向けの起動・環境構築手順を備えています。

## できること

- EVS×1、EVS–EVS、BothView×1、BothView–EVS、BothView–BothViewの5構成。
- EVS RAW、フレームのBayer画像（録画後に検証付き可逆圧縮）、露光トリガーと保存監査の記録。
- BothView Master／Slaveのフレーム撮像同期と、録画開始・終了の連動。
- EVS MasterのSync OutからSlaveのSync Inへクロックを供給するSDK設定。
- 各フレームカメラの露光信号を、その組のEVSに記録。
- 保存データの再生、MP4出力、Master／Slave記録の共通時計による自動照合。

同期検証では時刻差、揺らぎ、ドリフト、未対応の露光信号、フレーム欠番・保存失敗を確認できます。SDK設定の成功と、実機での同期精度の確認は区別しています。

## まず起動する

### Windows 11 x64

通常利用では、配布用Windows ZIPを展開して `Setup-Windows.cmd` を実行し、その後 `evsTools.cmd` で起動します。専用Python、OpenEBビルド、開発ツールの準備を案内・自動化します。BothViewにはVimba Xと対応USBドライバーが必要です。メーカーの利用条件への同意や管理者権限が必要な段階は画面で確認します。

Gitのソースだけには大きな配布アーカイブを含めていません。ソースから使う場合は、Python 3.11以降で配布ZIPの依存ファイルを復元してください。

```powershell
python scripts/restore_assets.py "C:\Downloads\evsTools-Windows-20261113-autosetup-preview9.zip"
.\Setup-Windows.cmd
.\evsTools.cmd
```

詳細は [Windowsセットアップ](WINDOWS_SETUP.md) と [Windows操作ガイド](README-Windows.html) を参照してください。GitHubの「Download ZIP」は、依存ファイルを含む配布用ZIPとは異なります。

### macOS Apple Silicon

既に環境構築済みなら `evsTools.command` を開きます。新しいソースチェックアウトでは、Git・Xcode Command Line Tools・Python 3.9以降と、別配布のMac用アセットが必要です。Vimba X本体はメーカーから導入してください。

```sh
python3 scripts/restore_assets.py /path/to/evsTools-macOS-arm64-assets-20261113.zip
./setup-evstools.sh
./evsTools.command
```

セットアップは固定したOpenEBのリビジョンと変更差分を復元し、`.openeb-local` に専用環境を作ります。通常の起動ではHomebrewやユーザーのPython環境を使用しません。macOS Intel、Linux向けの環境構築は未対応です。

## 同期構成

| 信号 | 配線 |
|---|---|
| EVS共通クロック | Master EVS Sync Out → Slave EVS Sync In |
| フレーム撮像 | Master Frame Line1 → Slave Frame Line1 |
| 録画ON／OFF | Master Frame Line2 → Slave Frame Line2 |
| Masterの露光時刻 | Master Frame Line0 → Master EVS Trigger In |
| Slaveの露光時刻 | Slave Frame Line0 → Slave EVS Trigger In |

EVS間の時計同期を使う場合は、両側で「EVSの時計同期を使う」をONにし、Slaveを先に、Masterを後に起動します。Sync配線とTrigger In配線は別です。端子・信号レベル・GNDは実機のメーカー資料に従ってください。EVS単体構成の録画開始・終了は各PCで操作します。

詳しくは [カメラ構成](CAMERA_CONFIGURATIONS.txt)、[トリガー設定](BOTHVIEW_TRIGGER_SETUP.txt)、[同期検証の使い方](bothView_HTML/SYNC_COMPARISON.md) を参照してください。

## 設定と記録

設定のひな形は `bothView_HTML/config.example.yaml` です。新しいチェックアウトでは必要に応じて `config.yaml` にコピーします。実際の `config.yaml` はGit管理しません。既存ファイルを上書きしないでください。

録画データの初期保存先は `bothView_HTML/records` です。カメラID、保存先、専用環境、ログ、移行バックアップ、配布ZIPはGitから除外しています。`git pull` は個別設定を更新する手段には使用しません。

## 開発・検証

```sh
cd bothView_HTML
../openeb-run.sh python -m unittest discover -s tests
node --test tests/test_both_viewer.js tests/test_capture_viewer.js tests/test_sync_comparison.js
```

Pythonの全テストにはOpenEBのネイティブSDKと内蔵の模擬カメラプラグインが必要です。実カメラは不要です。Windowsでは専用Python・SDKの設定を使用してください。

公開候補のファイルだけを点検する場合は、リポジトリのルートで実行します。

```sh
python3 scripts/check_repository.py
python3 -m unittest discover -s tests
```

2026-11-13時点でアプリのPythonテスト185件、JavaScriptテスト32件が成功しています。Windows実機での撮影・SDK導入は利用者の環境で動作報告があります。最新の共通時計自動照合はMac上の模擬記録とブラウザーで検証済みであり、Windows実機での新機能と物理的な同期精度は未検証です。

## ソースと配布物

- `bothView_HTML/`：アプリ、画面、カメラ制御、解析、テスト。
- `windows/`：Windows専用セットアップ、固定依存情報、SDKビルド補助。
- `environment/`：Mac専用環境の固定依存情報。
- `vendor/openeb/`：OpenEBの固定コミットとローカル変更差分。元の `openeb/` チェックアウトをGitの入れ子として登録しません。
- `distribution-assets.json`：別配布ZIPと復元対象ファイルのSHA256。
- `docs/GITHUB_HANDOFF.md`：GitHubへの初回アップロード・配布手順。

## ライセンスと出典

既存アプリのApache-2.0ライセンスと作者表示を維持しています。OpenEB、SilkyEvCam、メーカーのBothView資料・派生部分、配布ツールにはそれぞれの表示・条件があります。[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) と `third_party/` を確認してください。リポジトリのルートにあるライセンスを、外部SDKやメーカーコードの条件に代わるものとして扱わないでください。
