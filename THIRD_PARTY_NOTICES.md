# 出典と第三者のライセンス表示

この整理では、既存のライセンスと著作権表示を保存しています。メーカーコードやSDKに対する新しい再配布許諾を付与するものではありません。

| 対象 | 出典・表示 |
|---|---|
| bothView_HTMLの既存アプリ | ファイル内の作者表示および `bothView_HTML/LICENSE`（Apache-2.0）。ルートの `LICENSE` はこの既存表示のコピーです。 |
| OpenEB 5.2系 | https://github.com/prophesee-ai/openeb — 正確な固定コミットとローカル変更は `vendor/openeb/source.json`、`evstools.patch`。ライセンスと第三者表示は `third_party/openeb/` に保存。 |
| SilkyEvCamプラグイン | 既存 `SilkyEvCam_plugin_Source_for_MV500` 由来。ライセンスは `third_party/centuryarks/SilkyEvCam-LICENSE_OPEN`。変更差分中のメーカー表示を維持。 |
| メーカーBothViewサンプル | 既存 `BothView_V5_3/LICENSE.txt` を `third_party/centuryarks/BothView-LICENSE.txt` に保存。本文にはCenturyArks製品・サービス利用時の使用条件、改変時の表示維持等が記載されています。元のサンプル一式はこのGitに含めません。 |
| Vimba X / VmbPy / ドライバー | Allied Vision製。SDK本体やドライバーをこのGitに含めません。セットアップ時のメーカー提供物の条件に従います。Mac用アセット内の既存VmbPy wheelも元の表示・条件を維持します。 |
| uv | `windows/vendor/uv-LICENSE-APACHE`、`uv-LICENSE-MIT`。バイナリーは配布アセットへ分離。 |
| MinGit / Git、vcpkg、pkgconf、Python wheels | 配布アセット内の元のLICENSE・COPYING・METADATAおよびソースアーカイブの表示を維持。固定ファイルのハッシュは `windows/vendor/artifacts.json`、各lock、`distribution-assets.json` を参照。 |
| micromambaとconda-forge依存物 | Macの専用環境に使用。配布アセット内のmicromambaパッケージのライセンス表示と、取得した各パッケージの表示を維持。固定依存は `environment/openeb-osx-arm64.lock.txt`。 |

GitHubへの送信・公開、配布ZIPの添付は、このローカル整理とは別の操作です。現時点では送信先も公開範囲も設定していません。公開範囲を広げるときは、上記メーカー提供部分と配布アセットの扱いを確認してください。
