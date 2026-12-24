# First-party modules · Hub API 1.1

A catalog ZIP holds exactly one validated `module.json`, not JavaScript, a Python file, a path, a download URL or a driver. UI and host adapters ship with the Core. Installing a module verifies its bytes and leaves it disabled until the owner enables it. A local module cannot replace an official id. Updating uses an explicit available version; rollback selects only the previously installed version. Removing an official module disconnects it, not the user's files or settings. Reinstall is a separate deliberate action.

## Model similarity

After enabling `hub.model-similarity`, go to **Models → Model similarity** (or Home → Options). Choose one or three independent multilingual prompts, copy the *full* prompt, paste the answer into the corresponding box and verify. The narrow layout keeps whole cards; wide screens show three columns. Model logos are bundled LobeHub SVGs, with MIT notice in `core/views/model_similarity/assets/LICENSE.txt`. The match is a research estimate, not proof of identity. If the estimator cannot calibrate a percentage, the UI shows no percentage.

**What leaves the computer:** only anonymous HTTPS GETs to the fixed reference bank at `lm.ikale.io`. Replies never enter those GETs, a URL or the registry. The local worker accepts them over its private stdin; no API key, account, model call, credits or random-number service is required. A fresh manifest is requested each round; without access to it the program reports that the service is unavailable. No fake offline result or alternate provider.

**Install the optional runtime:** from the Core project folder, invoke `bin\python.exe -I -S -B tools\similarity_runtime.py`. This downloads exactly the locked Python.org Windows embeddable build and 16 PyPI artifacts (about 35 MB), checks package sizes/SHA-256 values and the CPython Windows signatures, and verifies the constructed tree before activation. The supporting runtime is isolated under `engines/similarity/worker-31411-r1`; do not commit it or copy an existing Python profile. `core/similarity-release.json` records artifact provenance for CPython 3.14.11, lmfpd 0.3.0 and dependencies. No changes to global Python/PATH, no UAC. Missing or altered runtime fails closed. The worker runs trusted pinned code with a restrictive Python audit hook; this is not an OS sandbox for arbitrary modules.

**Checks** (explicit local disposable sessions):
- `bin\python.exe -I -S -B tests\similarity_module.py`: registry/UI bridge, malicious/invalid input, lifecycle, concurrent disable, result calibration, privacy.
- `bin\python.exe -I -S -B tests\similarity_runtime.py`: offline transport and package contract; adding `--public-reference` tests the real estimator with *synthetic* local answers and restricted reference GETs. No model inference.
- `node tests\similarity_window.mjs`: real loopback Core, disposable Edge profile and an app-only 1/3-card visual test. Uses public-reference downloads for the real prompts; no access to the user's browser, clipboard or account. See script for exact screenshot path.

## Temperatures

Enable `hub.temperatures` and choose **Temperatures → Readings / Settings**. CPU and GPU use separate panels. Unit (°C/°F), desired refresh (0.9/1.5/2.5 s), and graph visibility are stored in this module’s local preferences. The settings survive disable, restart, and removal/reinstall.

**Sensor status in this release:** there is *no active hardware adapter*. Missing readings display an em dash, without derived core numbers or pretended charts. Opening the page does not request elevation or start a driver. The existing Rebuilt sensor installation is untouched. A future release may add an explicitly verified, signed companion with a bounded timestamped snapshot; the current catalog and view cannot request hardware, start executables, access credentials, or send readings.

`bin\python.exe -I -S -B tests\thermal_module.py` checks package identity, unavailable readings, persistent settings, rollback/reinstall, local spoof protection and the narrow static asset surface.

## Telegram Chatbot · local preview

The third optional 1.1 module is `hub.telegram-preview`. It has **Overview**, **Moderation** and **Settings** like the working Rebuilt navigation. The clearly marked preview ships with exactly three hand-written training examples. You can review one, flag/allow it, filter new examples and reset. Decisions remain in that view's memory and are discarded when it closes: no chat data, credentials, Telegram API or model inference, and no Telegram messages are filtered or deleted. This is not a live moderation agent. Old Hub Telegram installation and protected data are untouched.

**Design provenance, not a screenshot claim:** the current Rebuilt `telegram-nav.js` and `telegram_mod/panel_style.py` informed section naming, surface density and theme roles. The earlier standalone variant folder was not present at its original path, so this is not claimed to be a pixel copy of that file. Public dashboard guidance reviewed at [Taste Skill](https://github.com/leonxlnx/taste-skill/blob/bada7b70eb0c0f0d59ebfeac5c3022d54646b0eb/skills/taste-skill/SKILL.md) and [Unslop](https://github.com/heydamir/unslop/blob/7b01aa91a3f0074dadc00d6d4b3d098ab12dcbfd/skills/unslop/SKILL.md) was applied to the actual view: one primary review action, neutral shell tokens, no decorative gradient, compact controls beside their results and explicit sample labels. Mobile collapse and reduced motion are implemented; pointer or keyboard actions retain focus inside the review. No third-party skill executables or source implementations are installed.

- `bin\python.exe -I -S -B tests\telegram_preview.py` checks the signed-off scope and registry lifecycle.
- `node tests\similarity_window.mjs --telegram-preview --snap` uses the real authenticated program in a disposable headless Edge profile to check navigation and example actions; this preview has no network provider.
- `node tests\similarity_window.mjs --thermal --snap` checks the corresponding real thermal view, settings and restart; `--public-reference --snap` instead checks the model-similarity prompts and local synthetic scoring.

### Read-only migration evidence for real thermal data

The Rebuilt donor's `desktop_apps/cpu_telemetry.py`, `sensor_session.py`, `sensors.py` and `sensor_consent.py` establish distinct trust boundaries. The current donor `HubCpuSensors.exe` is a private **unsigned** 5,567,488-byte executable, SHA-256 `999e1f7dde0e53537aadda921a0e260b2a38787c7f6924bbf49f5e99434bdca2`; Windows Authenticode returned `NotSigned` in the read-only check. A pinned binary is not a signed publisher. Do not confuse that program with the separately signed PawnIO driver. No helper, UAC prompt, shared memory, device, driver or actual reading was opened during this migration.

A future native adapter may consume only an authenticated, read-only fixed v2 mapping if its ACL, session and trusted producer identity have been verified. It must validate the closed packet shape, provider/CPU family, PID, short heartbeat age (~4.2 s), unexpired 30-minute maximum lease, allowed phases, per-sensor types and units; extract only measured Celsius channels, preserve absent core indices as missing, and never send a lease token or raw packet to HTML/logs. A package temperature is not a core value, and the maximum of core values is not a package sensor. Stop polling on disable, shutdown or timeout. GPU data has a separate Windows/driver adapter, not this CPU lease. No launch/elevation on plain web navigation, no install/driver mutation and no fallback to profile data. If a future reviewed and signed companion needs rights, a deliberate native interaction and the real Windows prompt are required; cancellation must not loop. Until then the Core view truthfully stays unavailable.

## Local author API 1.1 · supported extension slots

A third-party local module does **not** need a built-in module ID. It can contribute the following actual surfaces with one reviewed manifest. See the [Ukrainian author instructions](../modules/local/AGENTS.md) and the [complete example](examples/local-focus-panel.json). The example is documentation only: this project does not silently copy or enable it in the owner's profile.

| Slot | What the user sees | Data/actions |
| --- | --- | --- |
| `sidebar.items@1` | A navigation item named by the author in UK/EN | Visible only after enabling the current manifest |
| `navigation.routes@1` | The module’s own native-styled page | 1–12 `note`, `toggle`, `choice` fields defined by the author |
| `home.cards@1` (optional) | A Home summary and an explicit Open control | Up to two current toggle/choice values; not a fake sample or auto-run |

Use an id in the `local.<slug>` namespace and the exact `core/workspace.schema.json` contract. Field ids must be unique. A choice has two to six unique declared options and a default that exists. The Core host renders all labels as text. Only the active & enabled module with its exact current pin and revision may change its own declared boolean/enum field. Unmodified settings survive a full host restart and disable/re-enable. Editing the manifest invalidates approval; old control values are not applied to its new identity. The Core never executes author code, loads external assets or opens URLs from a local manifest. No arbitrary shell commands, file/network APIs, icon HTML, raw insertion into the sidebar or WebView, or ad-hoc insertion into unrelated module pages. Broader extension slots require separate reviewed typed contracts.

**Developer verification:** `bin\python.exe -I -S -B tests\local_workspace.py` validates scope isolation and pin invalidation. `node tests\similarity_window.mjs --local-workspace --snap` copies only that sample to a brand-new disposable local-module directory; a real Edge/Hub user flow explicitly enables it, edits both controls, cold-restarts a fresh Python host and checks that a changed manifest refuses the old approval. It never installs the demo in the owner's project profile.

For thermal migration: the old donor source pins the intended PawnIO.sys SHA-256 to `fca6e7d58b0cf38dbb913a2b9e532f48629145d395f454b16a9f58e97b8d3940`; this is a source expectation, not a claim that a particular installed Windows driver has been examined or loaded. Its hash is separate from the verified `NotSigned` helper hash above.
