# Private source seed

This repository is the source of the new modular **AI Sync Hub Core**, not a copy of the older installed Hub, and not a Windows installer. Keep it private for development. The pilot can be tested on Windows without model-provider credentials. See [the Windows build notes](../desktop/README.md) and [OpenCode pilot coverage](../OPENCODE-PILOT.md).

## Exactly what is shipped

`tools/seed_audit.py` contains the complete explicit path list. Unknown files are never included automatically. Change this list only after inspecting a new file, its dependencies, its owner/license and its intended audience. Program source, synthetic module packages, tests, documentation, font source URLs, license notices and an editable mathematical icon are distinct from real account settings, installed modules, chat histories, screenshots and runtime binaries. The latter never belong in this seed. The old project and user profiles are not discovery inputs.

The read-only default checks each allowed path in two passes, requires regular files without reparse links or multiple hardlinks, pins vendor SVGs and notices, permits only reviewed text paths, and checks text for high-confidence private credential/path markers. This is a bounded review, not a guarantee that text can never contain personal information. Values are not printed on failure.

```powershell
# From a development copy with the tested local Python runtime.
& '.\bin\python.exe' -I -S -B tools\seed_audit.py
& '.\bin\python.exe' -I -S -B tools\seed_audit.py --list
# After every contributing worker confirms its edits are frozen:
& '.\bin\python.exe' -I -S -B tools\seed_audit.py --freeze
& '.\bin\python.exe' -I -S -B tools\seed_audit.py --verify-frozen <manifest-sha256>
```

The source-only snapshot is under `out/seed-<digest-prefix>/source/`; its neighboring manifest maps every approved path to its exact byte size and SHA-256. Only the **source** subtree belongs in the repository. Do not initialize Git in the live development folder, run `git add .` there, or import private application history. Before publication confirm private visibility, owner, branch head and write scope; upload from the reviewed source snapshot; verify the new remote commit/tree against the entire manifest. Do not force-push to an unexpected head. Inspect new files separately on subsequent releases.

## Clean checkout: build, then test

A standard-user Windows x64 machine needs the .NET Framework 4.x compiler, Windows tar and an installed Microsoft Edge WebView2 Evergreen runtime. It does **not** need Python, uv, Hermes, UniGetUI, pip or a model account. From a fresh source-only clone, run `.\tools\bootstrap.ps1 -Download -Verify` in PowerShell. The switch explicitly permits downloading exactly two upstream packages and four pinned Inter files; a signed-out offline build uses `-PythonArchive <archive> -WebViewPackage <nupkg> -FontDirectory <Inter fonts> -Verify` instead. A checkout with an existing bin/ or runtime/ is intentionally rejected; use the normal launcher there.

The CPython input is the [Astral python-build-standalone 20260610 release](https://github.com/astral-sh/python-build-standalone/releases/tag/20260610), CPython 3.11.15 Windows x64 MSVC install_only_stripped, 25,675,175 bytes, SHA-256 `f081a733b4e7ba0e5e5e12d533b3c795dbef3ecbebf92f0b4202e5329bf7c8ab`. This is an Astral distribution of CPython, not a python.org embeddable binary. See the release for its upstream licenses and source. Bootstrap validates the package and Python EXE before execution; it also validates the NuGet digest, loader digest and the loader's Microsoft Authenticode signature. The SDK's unmodified license is copied into the private build. The assembled Python license is preserved. No system configuration is changed and no downloaded binaries are published to GitHub.

The native host is compiled with exactly **one** trusted runtime inventory. Default local builds retain the original `desktop/runtime.lock.json`; clean public-input builds use `desktop/runtime-public.lock.json` with its own 23 exact SHA-256 pins and hard-coded manifest hash. Failed checks stop the build. The two inputs are not interchangeable just because their Python version labels match. Preserve file bytes when checking out source (see `.gitattributes`). Verify the synthetic UI using `Verify.cmd --quiet`; this does not imply a live provider/clean OS test.

The similarity module includes [Lobe Icons 1.107.0](https://icons.lobehub.com/) under its [included MIT notice and trademark attribution](../core/views/model_similarity/assets/LICENSE.txt). Its separate worker runtime and dependency archives, if installed on a developer's machine, are never published as part of this source seed.

## Runtime, dependencies and notices

- **Hub application:** Developed for the owner. The owner's UI source and a new human-readable geometric fallback icon are included for private development only; original opaque PNG/ICO files are not distributed. No project-wide MIT grant is implied. Decide on appropriate licensing separately before any public distribution.
- **Inter fonts:** Only the readable URL inventory and OFL notice are committed. Bootstrap fetches or locally verifies the four pinned Google Fonts Inter v18 WOFF2 files. Include the exact [SIL Open Font License and notice](legal/Inter-OFL.txt) with these files. [Upstream notice](https://github.com/google/fonts/blob/b0928647ba26c8d55548aa19feb2f7aeba622d4a/ofl/inter/OFL.txt).
- **OpenCode:** A separately installed upstream executable, not included here. [Official 2.6.7 release](https://github.com/anomalyco/opencode/releases/tag/v2.6.7); verify both package and executable before use. The engine protocol and version are intentionally independent of the module API. Local build data, credentials and the engine archive/EXE stay outside Git.
- **Python:** The pilot originally used a locally provisioned CPython 3.11.15 x64 distribution. `desktop/runtime.lock.json` pins 23 assembled library/loader files; the bootstrap rejects drift, rather than quietly accepting a different interpreter or rewriting pins. [Python 3.11.15 release](https://www.python.org/downloads/release/python-31115/) was source-only upstream; do not call the local distribution an official embeddable archive. The independently pinned public-input bootstrap above was built and tested from a fresh source-only Windows copy; the historical legacy inventory remains unchanged. No Python runtime or virtual environment is included.
- **WebView2:** The system Windows Evergreen runtime is an external prerequisite. The official [Microsoft.Web.WebView2 1.0.2903.40 package](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.2903.40) has NuGet SHA-256 `ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74`. Its `runtimes/win-x64/native/WebView2Loader.dll` is 165968 bytes, SHA-256 `462b36fd1be6ca9f7563466a89e57c41ef4a4def3e0a84fa885d203aea4a3aaf`; the package license SHA-256 is `0af8f1b807512aae39c2ac1aa4d0cae65cabecb6fd554b8439a5162a0d6eca55`. Do not redistribute without retaining applicable notices. No Microsoft binaries are included.
- **Build:** Use a Windows x64 system with the .NET Framework 4.x compiler and prerequisite runtime. Assemble the exact pinned source inputs via `tools/runtime.py`, then build via `tools/build.ps1`. The native app binary is intentionally not in Git. Tests must pass from an independent frozen-source checkout, not just the live folder. Hash equality of a runtime is not a substitute for checking upstream identity or signature.

A first private source commit is not a public release, an automatic updater, evidence of live provider calls, or proof of OpenCode feature parity.

No WOFF2, raster images, ICOs, ZIPs, DLLs, or executables are included in the source seed. A user-initiated clean build renders a fresh geometric icon and materializes each locally verified catalog ZIP from its exact JSON. See `core/font-sources.json` for public sources. No key, token or application session is needed.
