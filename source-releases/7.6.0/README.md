# 7.6.0 qualified public-core source candidate

This versioned source candidate contains the complete reviewed public-core source graph, based on frozen local-test RC2 with a narrowly qualified visual-source overlay. It is **not a standalone installer, signed executable, or published binary distribution**.

- SOURCE-MANIFEST.json: exact SHA-256 and byte counts of 129 core source/assets/marker/notices and the scoped project license, frozen source provenance, and four unused old cursor vectors deliberately omitted. No required core source file is absent.
- THIRD-PARTY-NOTICES.json: verified exact upstream Preact, HTM, Inter, JetBrains Mono resources and notices; Lucide static 1.96.0 and 0.468.0 exact icon source provenance; fixed official React Bits, Kokonut UI and ReUI application-integration notices.
- _system/hub/local-module-AGENTS.md: self-contained local module instructions with validated JSON example. _system/public-install.json identifies clean public install mode.

The composer model picker shows model rows only after confirmed sign-in; detailed CLI controls remain in WorkBuddy/account, and signed-out/error status is minimal and honest. The existing compact layout and dark/light visual design are preserved: 294 of 305 icon geometries exactly match verified upstream SVGs; nine use current verified replacements and two provider-like aliases use generic git-branch/globe. The 13 previously unqualified action SVGs use qualified Lucide artwork with existing sizing/classes. The public candidate uses four independently original neutral app glyphs, system cursors, and neutral provider labels (not official logos). Exact app-integrated BorderGlow CSS/interaction and overall layout animations remain as before. React Bits attribution and licence apply as part of the Hub application, not a standalone component pack; historical application-adaptation commit is not independently known.

Runtime dependencies are external and intentionally absent; no CPython, Qt, Chromium, CLI, SDK, Setup.exe, user profile, credentials, chats, old installer or optional native module is included here. The public catalogue reads metadata anonymously and separates acquisition from actual install. No optional module is preinstalled, no model availability/account status is invented, and no device/driver/elevation claim is made.

A separate qualified runtime/install/signing process and clean-machine test is required to deliver an installable release. The owner selected [MIT](LICENSE) for their copyright-controlled original 7.6.0 code, documentation and original neutral generic art to the extent owned. Third-party material, incorporated adaptations, fonts and icon licences remain applicable; the grant does not cover historical repository content, brand rights or artwork with unestablished ownership. The separate Orbit package has its own scoped MIT notice embedded in the distributable files and retains the visual-path provenance limitation.

## Українською

Усі потрібні файли ядра для подальшого складання включено. Додавати модулі треба добровільно через каталог. Чотири непотрібні старі курсори вилучено лише зі знімка; система використовує стандартний курсор. Ліцензійно підтверджені іконки та нейтральні авторські позначення замінюють неперевірену графіку. Це не готовий встановлюваний інсталятор: залежності, підписання, чиста інсталяція та остаточне рішення про поширення залишаються окремими етапами.

## Release review and integrity

The existing native update-review dialog is configured for the fixed public
repository [AI-HUB](https://github.com/newpc2026val-lgtm/AI-HUB). Its pinned
Ed25519 verification public-key fingerprint (SHA-256 of the raw 32-byte public
key) is `ace2d521d371e7ee4d8558d79331be90be129d6d98303d323c491446a2203876`. No private key is included.

The notification feed reads public release metadata only; an available
version is not evidence of a signed installer. The user may explicitly
check GitHub release metadata and select a local `release.json` and package.
The dialog validates the signature, repository, version, exact filename,
size and SHA-256 of the package. Only after successful validation and an
explicit confirmation may it create a newer, inert side-by-side
`package.pending` copy. This does not automatically download, run, replace,
elevate, or install an update. This project-level Ed25519 package integrity
mechanism is separate from Windows Authenticode / trusted publisher signing
and does not bypass any Windows warnings or controls.

## First-launch qualification

The public core identifies itself as 7.6.0. Absent Rooms and disabled browser bridge do not import optional modules or break UI state, diagnostics, security or the local helper. The exact pinned Python/Qt runtime was tested on Windows with a fresh isolated Known Folder lookup: real app.pyw smoke and normal default-profile startup, Home, Modules and return to Home, real local APIs, zero preinstalled optional modules, no model/account calls. External public metadata network access was intentionally blocked during this test; offscreen Qt validation is not a claim of hardware-accelerated display behavior on every PC.

## Default appearance

A fresh public profile opens in the dark theme with the existing qualified Slate mark. Host configuration sets the initial native and browser appearance before the first paint; already saved theme/icon choices are retained. The tested native Settings can switch theme and app-window/tray mark; a restart preserves explicit choices. The installer-owned shortcut uses the qualified dark default mark. Historical unqualified logo artwork is not reintroduced.
