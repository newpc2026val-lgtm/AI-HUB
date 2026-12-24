# AI Sync Hub Core

Private Windows development checkpoint. This is an early, independently tested source snapshot, not the complete Hub or an installer. The active 7.4.x application and its personal profiles are not part of this repository.

## Windows x64: build and test

From a fresh source checkout in Windows PowerShell, run ` .\tools\bootstrap.ps1 -Download -Verify ` (omit the surrounding spaces). This explicitly fetches pinned public CPython and Microsoft WebView2 SDK packages plus four pinned Inter font files, generates an original source-defined development icon and the exact catalog envelopes, verifies file fingerprints, builds the local launcher, and runs checks. An installed Microsoft Edge WebView2 Runtime is required for native smoke tests. To use independently verified packages offline, pass `-PythonArchive`, `-WebViewPackage`, and `-FontDirectory` instead of `-Download`. The script never installs system-wide packages or signs into a provider.

The pilot separates the host, OpenCode adapter, catalog manifests and test fixtures. The interactive fixture is a simulation, not a paid model response. An engine binary, user modules, credentials, chat databases, generated executables and real private assets are not shipped. See desktop/README.md and docs/release-seed.md for runtime pins and source provenance.
