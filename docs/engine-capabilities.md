# OpenCode adapter: coverage and boundaries

This is **not full OpenCode feature parity**. The host speaks the versioned `/api` contract of the official signed Windows x64 OpenCode 2.6.7 service on authenticated loopback. It does not bundle a copy of the OpenCode web UI or reuse a user's existing OpenCode credentials. No model call is made by opening Home, Models, a project, the catalog, or the app.

| Operation | Evidence on Windows | Boundary |
|---|---|---|
| Inspect signed engine | Genuine process: owner PID, loopback-only listener, Basic-auth rejection, version. Authenticated Hub route discovered 7 built-in agents, 3 commands, 2 skills, 341 integration descriptions; blank profile had no model/provider/session/MCP. | Presence of an integration is **not** a configured account. Discovery mode cannot send prompts or mutate sessions. |
| Startup, process death, managed version | Genuine signed executable, exact owner termination after disposable host crash; verified ZIP, publisher, executable checksum, blank-profile canary, temporary slot activation and held live lease. | Default is manual. Not a claim of live upgrade, profile migration, or arbitrary version compatibility. |
| Select a workspace | Native picker confirms exactly one local directory. Frontend receives only a short label and opaque grant. Each workspace connection requires explicit confirmation. | No global account/cache import, broad directory listing or URL supplied by the renderer. |
| Provider setup | Official integration methods and OAuth paths, supported public origins, explicit open/poll/cancel. Synthetic device flow tested end-to-end. | No live login tested. Generic key/env/command/custom enterprise host flows are not implemented here. |
| Choose model / agent | Available model/provider pair, optional advertised variant ID and advertised primary agent only. Signed real engine accepted changing the agent of an empty session. Synthetic model/variant change verified without generating a message. | Real selected provider must be connected to this separate Hub profile. No model names or entitlements are invented. |
| Session CRUD, history, queue, interrupt | Signed offline: create empty text-only session, read, rename, switch agent, diff empty, confirm deny, delete. Fixture: SSE stream, queue, cancel, interrupt, failure/reconnect without automatic prompt replay. | No external model produced a live answer during these checks. New live prompts require a separate deliberate user action. |
| Workspace details and changes | Session-scoped location; project-specific worktree allowlist; per-file path, additions/deletions, status only. Older Hub sessions can be loaded by explicit pages; native cursors never enter the renderer. Both fixture and signed empty diff verified. | No unscoped project enumeration, no raw patches, hidden/secret paths, absolute paths or other projects in the UI. Empty is distinct from not requested and unavailable. |
| Tool/permission display | Summarized assistant tool name+status only. Genuine signed policy returned deny for a synthetic read request without actually opening a file. Fixture allows one exact known harmless sample after a per-request choice; rejects unknown resources. | Real session tools deny by default. A separate native picker can grant a single unchanged .txt/.md file in the selected workspace for one new session only. Every read request needs fresh confirmation; an official standalone policy test verified that a previous once did not persist, another file and editing were denied. No real tool invocation or external transfer was tested. No shell, tool execution, always-approve, prompts, directories or command outputs in tool projections. |
| Files and drafts | Separate host-owned draft module, Windows user-bound encryption. Home/Models overview returns no conversation or OAuth detail. | Attachments are never silently sent. Draft and Desktop UI coverage lives in their dedicated tests. |

Source: installed signed service `/openapi.json` and [official OpenCode project](https://github.com/anomalyco/opencode).

From the new Core folder run each command with `bin\python.exe -I -S -B`:

- `tests/engine_contract.py` and `tests/engine_surface.py`
- `tests/engine_offline.py --signed` and `tests/engine_workflows.py --signed`
- `tests/engine_managed.py --signed` (temporary staged slot and disposable migration profile only)
- `tests/engine_sessions.py --signed` and `tests/engine_permissions.py --signed`

Omit `--signed` for ordinary fixture-only testing. The signed checks use disposable test profiles. No real authentication, provider credits, external API calls, model tool invocation or production slot change is required. On crash, the test waits for both the signed process and its dedicated lifecycle watcher to exit; neither uses the user's normal project as its working directory.
