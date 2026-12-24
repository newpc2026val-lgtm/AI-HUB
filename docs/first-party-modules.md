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
