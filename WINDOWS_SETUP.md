# evsTools Windows版（2026-11-13・日本語Windows展開修正版）

Windows 11 x64向けの配布候補です。5構成の撮影・保存・再生、単体構成の役割選択を共通コードで提供します。
Macでの共通機能テスト、Windows向け処理の模擬テスト、PowerShellの構文と設定処理は確認済みです。
**Windows実機でのインストール、OpenEBのネイティブビルド、カメラ撮影は未検証です。**

## 新しいWindows PCでの準備

1. ZIPを「すべて展開」し、中の `evsTools-Windows` フォルダを `C:\evsTools` に置きます。
   `C:\evsTools\Setup-Windows.cmd` がある状態にします。内蔵NTFSドライブ上の短い半角英数字の場所を使います。
   初回は40GB以上の空き容量とインターネット接続が必要です。開発ツールの導入分も考慮し、余裕のあるドライブを選んでください。
2. `Setup-Windows.cmd` をダブルクリックします。
   最初の画面で「BothView（フレームカメラ）も使う」を確認して「セットアップ開始」を押します。
   EVSだけを使う場合はチェックを外します。カメラをまだ接続していなくても準備できます。
3. Windowsの許可画面が出たら、導入内容を確認して進めます。
   不足するVisual Studio 2022のC++開発ツール・Windows 11 SDK・英語パックをMicrosoftから導入します。
   必要な場合はWindowsの「長いパス」を有効にします。手動の項目選択やコマンド入力は不要です。
4. 再起動の案内が出た場合は、Windowsを再起動し、同じ `Setup-Windows.cmd` をもう一度開きます。
   準備済みの開発ツールは再利用します。自動再起動やログイン時の自動実行は行いません。
5. 専用Python・Git・OpenEBの準備を待ちます。初回のOpenEB構築は時間がかかります。
   画面を閉じずに待ってください。中断・失敗した場合も同じセットアップから再実行できます。
6. BothViewを使う場合は、Vimba XとUSBドライバーもセットアップから準備します。
   未導入ならメーカーの利用条件を開き、確認・同意後に公式サイトから自動取得します。
   Windowsの許可後、メーカーの自動インストール機能で導入します。USBフレームカメラは先に接続しておいてください。
   Vimba X付属またはWindowsのドライバーストアにあるAllied Vision USB用INFを選び、Windows標準のPnPUtilで準備・適用します。
   VmbPyも導入後のSDKに付属するものを専用Pythonへ設定します。
   自動取得できない場合は、公式ページから取得したインストーラーを選ぶ画面になります。
   USB用INFを確認できない場合やカメラ未接続時は、追加確認が必要であることを表示します。
7. 最後にSDKと接続カメラの診断結果が表示されます。
   「アプリの準備完了」になったら `evsTools.cmd` で起動できます。
   カメラ未接続・未検出の場合はその旨が表示されます。接続後に `Check-Windows.cmd` で確認してください。

Python・Git・CMake・FFmpegの個別導入、OpenEBの手動ビルドは不要です。
専用環境は `.windows-local` に作成します。セットアップ後にフォルダを移動したい場合は、移動先で専用環境を作り直します。
録画済みデータと `bothView_HTML\config.yaml` はセットアップで上書きしません。

## カメラごとの準備

- BothViewのフレーム側： [Allied Vision Vimba X](https://www.alliedvision.com/en/support/software-downloads/vimba-x-sdk/vimba-x) とUSBドライバー。
  USBカメラを接続してからVimba Xを導入するとドライバーを自動導入できます。後からVimba Driver Installerでも導入できます。
- SilkyEvCam／BothViewのEVS側： [CenturyArksのWindows向け案内](https://centuryarks.com/download-2/) の該当機種のUSBドライバー手順。
  この配布物にはSilkyEvCam対応のOpenEBソースが含まれます。SDKの手動構築は不要です。
- Prophesee EVK： [PropheseeのUSBドライバー手順](https://docs.prophesee.ai/stable/installation/windows_openeb.html#camera-usb-drivers)。

メーカーのインストーラーとドライバー本体は配布ZIPに同梱していません。Vimba Xは同意後に公式サイトから取得します。必要な許可とメーカーの利用条件は、導入時に確認してください。
メーカーのViewerでカメラを確認したら、evsToolsの起動前にViewerを閉じます。

## 自動セットアップが変更する場所

- Windows共通：不足するVisual Studio 2022 Build Tools・Windows 11 SDK・英語パック、必要な場合の長いパス設定。
- evsTools専用： `.windows-local` 内のPython・Git・OpenEB・依存ライブラリー・設定・ログ。
- カメラ用ソフト：Vimba XとUSBドライバーはメーカーのインストーラーが導入します。

開発ツールはMicrosoft公式配布元から取得し、有効なMicrosoft署名を確認してから実行します。
vcpkgのレジストリーキャッシュも `.windows-local\cache\vcpkg-registries` に指定します。
同梱GitはGit for Windows公式のMinGit 2.56.1で、公式SHA256を照合して展開します。
アプリの準備とSDK構築は通常の権限で進め、Windows共通の準備だけ許可画面を出します。

## Vimbaだけを後から準備する場合

`Install-Vimba-Windows.cmd` を開くと、OpenEBのビルドを再実行せずVimba X・USBドライバー・VmbPyの準備とカメラ診断を行います。
実行中のセットアップ・カメラアプリがある場合は終了後に開いてください。
利用条件への同意とWindowsの許可は画面で確認します。既存のVimba Xは再利用します。
再起動を案内されたら再起動後に同じファイルを開いてください。

## 普段の操作

`evsTools.cmd` → 構成を選択 → カメラID・役割を確認 → 起動。
ブラウザーが開かない場合は `http://127.0.0.1:5050/` を開きます。
終了は先に画面で録画を停止し、起動したコンソールで `Ctrl+C` を押します。
録画中にコンソールの×ボタン、タスクマネージャー、PCの強制終了を使うと保存処理が完了しません。

- EVS×1：Master／Slaveどちらも録画開始・停止はこのPCで操作します。
- EVS–EVS：このPCに2台を接続し、録画をまとめて操作します。
- BothView×1：MasterはPC操作、Slaveは外部の撮像・録画信号に追従します。
- BothView–EVS：BothViewをMasterとして、このPCで3台分を操作します。
- BothView–BothView：このPCに2組を接続し、Masterにする組を選びます。

別PCにBothViewを1組ずつ接続する場合は、各PCでBothView×1を選択します。
EVSの時計同期を使うときは専用Sync配線を行い、時計同期を有効にします。
録画操作・撮像信号・時計同期は別の仕組みです。詳しくは `CAMERA_CONFIGURATIONS.txt` を参照してください。

## 既存のOpenEB / Metavision SDKを使う場合

新規セットアップは専用OpenEBを作成します。共有SDKを利用する場合は事前に `Configure-SDKs.cmd` で明示的に指定します。
Windows x64 / Python 3.11に対応するSDKを使用してください。
設定画面では既定の `C:\Program Files\Prophesee` も検出します。
別の場所に導入済みなら `Configure-SDKs.cmd` でSDKとVimba Xのフォルダを指定します。
SDKを自分でビルドする場合は、ビルド元ルートを指定しても利用できます。
特殊な配置は `.windows-local\settings.json` の `pythonPaths` / `dllPaths` / `pluginPaths` / `ctiPaths` に追加します。

VmbPyはインストールしたVimba Xに付属するwhlを使います。自動検出できない場合は
`Configure-SDKs.cmd` でそのwhlを指定します。VmbPyだけを最新版へ入れ替える方法は取りません。

一部のSDKは時計モードの読戻し定義が欠けています。その場合は設定命令が成功したことを使い、
画面と記録には「読戻し未確認」と明示します。別のエラーやモード不一致は失敗として扱います。
同梱OpenEBソースにはこの定義の修正を含めています。

## 専用環境と保存データ

- `.windows-local\python`：uvが管理するPython 3.11。システムのPython登録・PATHは変更しません。
- `.windows-local\tools\mingit`：このソフト専用のGit。システムのGit設定は変更しません。
- `.windows-local\venv`：このソフト専用のパッケージ。
- `.windows-local\openeb-source` / `openeb-build` / `openeb-install`：専用SDKのソース・ビルド・導入先。
- `.windows-local\vcpkg` / `cache`：専用のネイティブ依存関係とキャッシュ。
- `.windows-local\settings.json`：このPCのSDKパス設定。
- `bothView_HTML\config.yaml`：撮影構成・カメラ設定。初期値は `config.example.yaml`。
- `bothView_HTML\records`：初期の保存先。撮影画面から変更できます。

動画書き出しは専用Pythonパッケージ内のWindows版FFmpegを使用します。
マシン全体のPATHから別のFFmpegや別のSDKを拾わない構成です。
SDKを利用する各プロセスでDLLの検索先を登録し、録画サービス終了時はWindowsのBreak信号で保存完了を待ちます。
設定や録画は配布ZIPに含めていません。

## 困ったとき

- Vimba X： `.windows-local\logs\vimba-install-latest.txt` に導入とUSBドライバーの結果を記録します。 `.windows-local\vimba-install-result.json` はSDK検出とUSBパッケージ準備の状態です。
- 「USB用INFが見つかりません」：Vimba X本体の導入と、USBカメラへのドライバー適用は別に確認します。カメラ接続後に `Check-Windows.cmd` で診断し、必要ならSDK付属のVimba Driver InstallerでUSBカメラ用ドライバーを確認してください。
- libffiの構築でautoconf-wrapperが404：OpenEBで不要なBoost.Pythonまで取得していたことが原因です。この版はWindows用の依存定義を `windows/vcpkg-openeb.json` に分け、OpenEBの本体・サンプルが使うBoost部品を明示しています。アプリ用の専用Pythonとpybind11は引き続き使用します。
- 依存構成： `windows/dependency-audit.json` に、実ソースのBoostヘッダー・リンク対象とWindows向け依存グラフの確認結果を記録しています。OpenEBの版と既存の基準コミット、Boost以外の依存指定は維持しています。
- pkg-configの取得が404：MSYS2の古い2.1.0配布が削除されています。この版では、公式SHA512を確認したpkgconf 2.3.0を同梱し、専用フォルダー内で使用します。ビルド時のPKG_CONFIG指定をvcpkgへ渡します。
- Boost Waveの展開で `Invalid empty pathname`：日本語WindowsのCMake/libarchiveと特殊文字のファイル名の組合せで発生する問題です。この版はBoost Wave 1.84.0を公式SHA512で検証し、専用Pythonで全ファイルを展開します。依存バージョンは同じです。
- 詳しい実行結果： `.windows-local\logs\vcpkg-install-latest.txt` にvcpkgの出力を保存します。構築中のほかの外部コマンドは `native-プロセス番号.txt` に保存します。
- ログを送る場合： `Collect-Windows-Logs.cmd` を開くと `diagnostics` フォルダーにZIPができます。録画ファイルと撮影用config.yamlは収集しません。
- 再起動待ち：先にWindowsを再起動してから同じ `Setup-Windows.cmd` を開きます。再起動前の再実行では構築を開始しません。
- 許可のキャンセル・開発ツール導入失敗：再実行できます。 `.windows-local\logs\prerequisites-latest.txt` を確認します。
- セットアップ全体： `.windows-local\logs\setup-latest.txt`。進行状態は `.windows-local\setup-state.json`。
- 「未準備」と表示：SDKの読込みに失敗した項目が残っています。アプリの準備完了とは区別しています。
- 初回ビルド失敗：`.windows-local\logs\openeb-build-latest.txt` を確認。ツール不足、空き容量、ASCIIの短いパスを確認し、`Build-OpenEB.cmd` で再実行します。
- DLLエラー：`Check-Windows.cmd` の結果を確認。SDKのPython 3.11対応、SDKとプラグインの版、Vimba XとVmbPyの組を照合します。
- カメラ未検出：まずメーカーのViewerとデバイスマネージャーでUSBドライバーを確認します。ほかのViewerを閉じて再検出します。
- 診断結果：`.windows-local\logs\check-latest.json`。SDKの導入先と読み込みに失敗したモジュールが分かります。
- ポート競合：自分で起動したevsToolsを終了してから起動。使用ポートは5050と5001～5004です。

## 同梱物と検証範囲

アプリ、Windows x64用の固定バージョンのPythonパッケージ、uv 0.13.7、
Mac環境で使用中の修正済みOpenEB 5.2.0ソース（SilkyEvCam＋EVK対応）、固定版vcpkgソース、Git for Windows公式MinGitを同梱しています。
uvとMinGitには公式配布物のSHA256、Pythonパッケージには依存関係ロックとSHA256を使用します。
OpenEBはWindowsでビルドするため、Macの実行ファイルや共有ライブラリを流用しません。
メーカーのWindowsドライバー、Vimba Xのインストーラー、有償SDKは同梱しません。
各同梱物の元のライセンス・著作権表示は保持しています。一般公開は行っていません。

Mac上では再実行・再起動判定・準備完了判定・署名の判定処理とPowerShell構文を検査しています。
Windows実機での自動導入、許可画面、再起動後の続行、初回ビルド、カメラ接続・録画・終了、再生・MP4書き出し、
2組同時接続時の帯域とMaster/Slave信号は、Windows側で確認が必要です。

参照：
[OpenEB公式Windows手順](https://docs.prophesee.ai/stable/installation/windows_openeb.html)、
[CenturyArks Windowsセットアップガイド](https://centuryarks.com/wp-content/uploads/2026/09/OpenEB_SetUp_Guide_Win_JP_rev1_0.pdf)、
[Vimba XのWindows導入手順](https://docs.alliedvision.com/vimba_x/installation.html)。

Vimba自動導入の確認範囲：Macで公式フォーム解析、同意必須、署名の判定、USB用INFの選別、SDK検出、ダウンロード処理の模擬検査を実施。
Windowsでの実ダウンロード・自動インストール・USBドライバー適用とカメラ撮影は未確認です。
参考：https://docs.alliedvision.com/vimba_x/installation.html 、https://docs.alliedvision.com/vimba_x/driverInstaller.html
