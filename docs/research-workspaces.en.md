# Research workspaces

[User guide](guide.en.md) · [简体中文](research-workspaces.md)

**Research space** (`/workspaces`) is independent of the existing [research exploration and paper planning](research.en.md). Each project combines files, references to library papers, native Codex/Claude/Antigravity/Pi sessions, Git/Beads and a server-side LaTeX editor. Reading, translation and offline HTML export keep their existing behavior. Research spaces require the running EasyRead service; they are not an offline PWA editor.

For remote execution, see [SSH remote research workspaces](remote-workspaces.en.md): server management, readiness validation and the same workspace interface with remote files and Ask AI. Unless stated otherwise, the host paths and permissions below describe local projects.

## Trust boundary — read before enabling

This is a **trusted, private, single-user development workspace**, not a multi-tenant hosting service. Sending an Agent message, discovering native commands on demand or opening its native terminal starts a CLI with full permissions, native tools, Skills and MCP. The Agent can execute commands, modify files, access network services and use credentials available to the EasyRead service account. The project directory is its working directory, **not an OS sandbox**. Paper-reading and translation tool policies are unchanged.

Use a dedicated OS/container account, keep Docker's loopback binding unless needed, set an access code before network exposure, and use HTTPS. Do not mount your entire home, SSH directory or Docker socket. Only import projects you intend to inspect and trust. Importing or opening a project must not execute imported Git hooks, Beads configuration, Agent startup instructions or TeX. Review project configuration before explicitly starting an Agent. Exports may contain secrets that **you or the Agent wrote into project files**; review them before sharing.

## Start a project

1. Open **Research space** beside the research/library navigation. Create a project with a name, description and default Codex, Claude, Antigravity or Pi engine. Search by name/description, edit these fields later, or delete with confirmation.
2. Projects live under `<library root>/workspace/<random-id>`. The random lowercase directory name never changes when the display name changes. A new project initializes `README.md`, `AGENTS.md` or `CLAUDE.md`, Git and Beads when the prerequisites are available. A missing tool is a capability error, not a fake initialized repository; install it before retrying that operation.
3. The file tree loads on demand: opening a project lists its root; expanding a folder fetches only its direct children. Collapsed folders and their descendants are not polled. Hidden/configuration folders such as `.venv` and `.git` remain available to expand; nothing is deleted or excluded. Expanded folders are restored per project. Create files/directories, upload, rename, move or delete. Markdown, images and PDFs have previews; text files can be edited. The file tree and linked-papers sections collapse independently. With no file selected, AI fills the remaining space; closing a preview returns that space to AI. Drag the splitters to resize panels.
4. External changes from an Agent or Git are polled. An unsaved editor buffer is not silently overwritten. On a save conflict, reload the latest version or save a separate copy after comparing; do not discard your draft just to clear an error.

Direct project entry shows a neutral loading state rather than briefly painting the project index. A failed read keeps the project URL and offers an explicit reload action.

**Lower-overhead access:** the selected page keeps its original refresh cadence. Session lists omit old input bodies; unchanged session polls return a small acknowledgement plus live terminal ownership, preserving history, input receipts and pending questions. Inactive application tabs pause main-view polling and refresh when selected again; autosave, server-side Agents, native terminals and compilation keep running. Unchanged files, trees and compile state can return small acknowledgements, while changes still return complete content. The sidebar no longer repeatedly fetches unlinked candidates; the Link papers picker retains full candidate search. Packaged JS/CSS and similar assets support bounded gzip caching with existing ETag validation; private APIs, PDFs and streaming responses are not included. Windows conservatively retains full file reads; the other optimizations still apply.

File saves stage the displaced disk inode and submitted draft under `.easyread-revisions/` (also included in exports) so concurrent Agent writes are never lost. Clean, conflict-free saves immediately discard the redundant draft copy and retain only a small rolling window of recent unmodified displaced disk snapshots, automatically pruning older clean saves; real save conflicts and displaced inodes mutated by late open-descriptor Agent writes are never auto-deleted. This is not cross-process transactional CAS: the path can briefly be absent, but competing writes are not overwritten during publication. If retained conflict/recovery entries reach 300 entries or 200 MiB, saving pauses until you explicitly remove unneeded revisions through the file tree. Recovery files cannot themselves be overwritten; save a copy to an ordinary path. The filesystem must support hard links for complete-file publication. Managed Git operations likewise retain observed configuration conflicts; late writes to sanitizer-owned temporary handles are outside the guarantee. Stop external Git/Agent writers before managed Git operations.

Projects sort by **recently opened**: a successful foreground entry or return to a loaded project tab records one server timestamp. Background polls and file edits do not count as visits. Projects older than seven days fall into the collapsed “Projects from 7+ days ago” section; search still includes them. Legacy projects without a visit record fall back to creation time until opened again. Visits are stored server-side for both local and SSH projects, and returning to the project list refreshes its order. The original `updated` field remains a project-metadata timestamp, not an aggregate file-modification time. Research spaces use their own tabs in the multi-tab shell. The “+” action and the default post-authorization destination remain the library.

Ordinary-file editor settings (gear button) offer an immediate 10–22px font slider, defaulting to 13px and remembered per project/device without rebuilding the editor or changing drafts/undo. Go to line is retained inside settings. LaTeX keeps its existing separate font control; source font size does not affect image/PDF previews. Autosave is on by default, with an explicit off preference. Type `@` in chat to select project files as removable context chips. Choose a directory ending in `/` to browse its children, or type a path such as `@research/`. Suggestions also include loaded files, without scanning the entire project. Keystrokes share an in-flight listing of the same directory, and failures from dismissed suggestions do not surface later; the native CLI reads current file contents on demand. Current-project Markdown file links open in the preview, and tool activity is collapsed inside its own conversation turn, not a global activity list; intermediate tool retries do not permanently mark a successful turn as failed. Enter sends; Shift+Enter inserts a newline (Ctrl/⌘+Enter also sends).

### Reading-first layout

Chat and terminal share a compact heading. Healthy sessions no longer display permanent Pi permission/capability prose. Model/native identity details live in the session menu, and library API setup in the project menu/link dialog. Autosave and font size are inside the editor gear; Save and Source/preview stay directly reachable. Actual errors, pending questions, active work and Stop controls remain visible; longer recovery guidance opens through Details.

On phones, file/paper navigation starts collapsed and opens as an overlay from the header icons, closing after a file is selected. The header switches focus between the open file and chat/terminal/PDF instead of stacking two partial-height panes. These switches retain editor state, drafts and terminal processes; desktop split panes remain. Terminal colors follow the EasyRead theme with no independent selector.

Vertical terminal swipes use the touch-to-wheel approach illustrated by [dinotty](https://github.com/xichan96/dinotty), leaving scrollback and full-screen TUI behavior to xterm. No Dinotty code or service is bundled. Gesture thresholds, cancellation, selection, composition, multi-touch and cleanup were checked with local Chrome touch emulation and actual ttyd/SSH; physical iOS/Android keyboard and selection-handle behavior still needs device feedback.

### Papers and conversations

In local projects, search the EasyRead library and **link** papers. Links retain the original document ID; PDFs, notes and annotations are not copied into the project. Unlinking does not delete the library paper. A click opens a compact popover near the pointer with basic metadata, Read and Copy citation only; double-click opens the reader. Project MCP lets the Agent search/read library papers, notes and annotations, and link/unlink references. A project export does not include the linked library's original papers; preserve the library separately when moving installations.

Each project can have multiple Codex, Claude, Antigravity and Pi sessions. Choose a native engine for each session; switch, rename, cancel or remove sessions independently. New sessions offer a searchable model selector, refresh and custom IDs. “Use CLI default” keeps an inherited preference; resumed Codex sessions resolve and apply current native defaults rather than accidentally retaining old turn settings. Codex prioritizes an explicit catalog or cache, falling back to a bounded native `model/list` metadata query; Claude uses aliases, configuration and observed model names without additional model turns. Suggestions do not guarantee account/provider availability, and refreshes preserve existing choices. Creation and Session actions → Model and reasoning effort configure this session only; empty values inherit CLI defaults. Codex prefers model-advertised levels (including max/ultra where supported), while Claude and Antigravity use their own low/medium/high/xhigh/max values without silent cross-engine mapping. Active work or an open terminal blocks settings changes. Refreshing, selecting another file and switching to LaTeX do not intentionally create a fresh native conversation. Native session IDs and project-owned conversation state persist. Existing CLI login/configuration remains in the service account's CLI home. A native terminal is offered only when terminal support is available; a CLI session cannot run concurrently in chat and the terminal. Full Docker includes `ttyd`; source/desktop installations without it can still use chat.

**Show native terminal** now switches the same AI pane; **Back to graphical interface** hides but retains its connection and running work. GUI history can synchronize, but sending is disabled while the terminal owns the session. Use the confirmed **Stop and close terminal** action before continuing in GUI. Switching sessions retains their open terminals; ended/deleted frames are removed, with the existing server terminal limit retained. Both entrypoints share native identity/history but are not two interchangeable views of one running process. **Refreshing or closing the browser still disconnects the native terminal and ends its process.** Use ordinary execution/native Goal for work that must outlive the page; ttyd disconnect behavior is unchanged in this release.

### Pi transcript compatibility and recovery

Native Pi records include `bashExecution` commands, whose `command/output` fields do not require `content`. System/tool/custom/summary records remain in native files rather than being fabricated as chat text. Export preserves original records; import changes structural header identity/cwd fields and removes nonportable fork origins, without rewriting historical commands, output or signed content.

Files, linked papers and sessions load independently. A session read failure does not block the file tree, editing, previews or LaTeX controls, and is not classified as an SSH outage. Corrupt or incomplete native records show a scoped reconciliation warning while retaining saved history, drafts and native IDs. **Reload session** retries reads only: no deletion, command replay or replacement conversation. Successful validation clears only that warning, not unrelated errors.

Unresolved warnings prevent new sends/terminal launches for the affected session, while an existing terminal and cancellation remain usable. Inactive corrupt sessions do not block healthy ones; a still-active unidentified writer retains conservative same-engine exclusion. Complete validated prefixes may display while a JSON/UTF-8 tail is being written; strict import and continuation still require complete records. Do not delete native files merely to clear a warning.

### Native commands, steering and pending input

Pi GUI uses **resident Pi 1.6+ RPC**. Completion follows native `agent_settled`, not process exit; extension settlement is shown separately from a finished reply. A resident process is not an active turn, and silence is not guessed to mean a subagent is running. Idle reclamation preserves native identity, cwd and history.

- Pi hides Stop only after the current runtime generation is confirmed released and no work or reconciliation remains. Missing release evidence keeps the recovery control available.
- **Send / Queue / Steer / Stop** share one row. Ordinary input during Pi work uses its native follow-up queue; Steer targets only the observed run. Codex retains native steering; Claude exec does not claim equivalent queue support.
- Type `/` or `$`, or open Commands, to discover the current native inventory. Initial discovery may start the CLI and load project extensions, but does not call a model to discover commands. Pi exposes verified extensions, templates and Skills; `$skill-name` maps only to a discovered Skill. `/help`, `/new`, `/model`, `/settings`, `/name`, `/stop` and `/compact` reuse GUI/native controls. Pi `/goal` remains a native extension, not Codex Goal. Unknown or TUI-only login/tree/branch commands are never submitted as ordinary model prompts.
- Pending input distinguishes **locally recorded, awaiting acknowledgement, queued, delivered, failed and unknown outcomes**. Clear removes only undelivered native queue items. Stop never resends them. Uncertain text, attachments and receipts are retained for manual reconciliation, without automatic retries.
- Native Pi select/confirm/input/editor requests keep their request identities. Respond and Stop remain usable while submission acknowledgement is outstanding. Human wait and known native settlement do not consume the idle acknowledgement deadline. **Pi 1.6 `session_start` startup-hook dialogs are not supported**: the UI reports the limitation rather than claiming success. Stop, use the native terminal, defer the extension dialog, or use a verified compatible Pi version.

Expired Pi dialogs are folded into history instead of displaying disabled reply/cancel forms. Interrupted sessions expose **Reload session**, preserving the draft. Only an explicit new message continues work; old questions are never replayed. Stop reports whether further runtime reconciliation is still required.

After an unclean restart, an unreleased Pi generation with no owned process handle blocks a replacement writer until an operator reconciles the old process and native records. The service does not guess PIDs, create a replacement conversation or forcibly unlock on retry. The design references Pi WebUI native delivery/queue patterns and T3Code lifecycle/identity boundaries without copying their application stacks.

### Long-running execution, input and resource lifetime

**Ordinary execution** supports long-running instructions, Skills and plugins without requiring a Goal. Codex runs in a server-owned App Server; navigating, switching sessions or closing the browser does not cancel accepted work. A leading `$skill-name` is resolved against the native project skill list. Other prompt text is preserved. Unsupported runtime capabilities fail explicitly, without silently creating a different conversation or fabricating continuation prompts.

**Native Goal** is optional. Enter a goal or `/goal <objective>` to use Codex's own continuation lifecycle, with pause/resume/clear controls. Ordinary execution ends according to the CLI/Skill; one completed turn is not proof the research objective is complete. **Steer** sends additional guidance to the observed turn; stale-turn errors preserve the draft.

Native questions, approvals and MCP elicitation appear in their session. Blocking requests wait for an explicit answer; leaving the browser neither loses the question nor grants permission. Answers are bound to request identity and runtime generation. After a restart, expired handles are not replayed. Default-mode Codex questions also depend on native features such as `default_mode_request_user_input`. Unsupported complex forms/device-verification flows remain decline-only.

History stays on disk. Session lists contain summaries; selected history and updates are bounded and older messages load on demand. This implementation lazily owns a runtime per active session, not one permanent CLI per historical conversation. Idle reclamation checks turns, goals, queues, tools, descendants and pending requests; waiting for an experiment/user or unknown liveness is not idle.

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `EASYREAD_WORKSPACE_MAX_ACTIVE` | `4` | Service-wide active work limit, including Claude exec |
| `EASYREAD_WORKSPACE_MAX_RUNTIMES` | `8` | Loaded Codex/Pi runtime limit |
| `EASYREAD_WORKSPACE_IDLE_GRACE` | `300` | Proven-idle grace period, seconds |
| `EASYREAD_WORKSPACE_TURN_TIMEOUT` | `0` | Optional workspace Claude exec deadline: zero is unlimited; positive seconds have no one-day ceiling |

Codex ordinary turns and Goals do not use the previous one-hour/24-hour task timer. Short RPC timeouts are separate from execution duration. Capacity exhaustion returns HTTP 429; there is **no durable cross-session queue or automatic resubmission** in this iteration. Pause/stop other work or wait for reclamation before submitting again. Stop keeps history; deleting sessions is not required for resource release. Unknown native liveness conservatively retains resources and may require explicit Stop. Codex input/event queues each have an 8 MiB serialized-payload budget. Pi transport frames and queues allow 30 MiB to accommodate the existing image-request budget; pending requests have a combined 1 MiB budget. These are not RSS limits or memory limits on experiments launched by the Agent.

Sessions still share project files. Use separate projects/worktrees for concurrent code writers and separate experiment output directories. Automatic worktree creation and cluster scheduling are out of scope; preserve external job IDs, logs and checkpoints to avoid duplicate experiments.

**Preview and upgrade:** use a library copy for review. Back up complete metadata and stop the old service before switching; do not let the legacy JSON version and journal version write the same project concurrently. The preserved state.json does not include new journal messages and is not a direct rollback file.

**Recovery boundary:** backend/runtime exit interrupts work. Reopening preserves history and requests explicit reconciliation before continuing; it cannot resurrect a killed experiment process. An independent external runner is not implemented. Claude exec and Antigravity headless stream-json can run long instructions, but neither advertises Codex Goal or bidirectional-input parity. Antigravity keeps the service account's native `HOME` (preserving host auth, Skills, MCP, Git and SSH), does not inject a project stdio MCP flag or support per-session embedded native TUI sync, and project archives preserve Antigravity history while native SQLite trajectories remain host-local (start a new session after importing a project).

### Git, Beads, import and export

Official `bd init` creates a local Git bootstrap commit (`bd init: initialize beads issue tracking`) for a new project’s initialization files. This upstream bootstrap behavior never pushes. Subsequent commits, remote changes, pull and push are explicit operations; force push is not provided. Configure your identity and remote credentials for the service account; never place tokens in a remote URL or export. Imported hooks/configuration are not trusted merely because they arrived in a ZIP.

Beads (`bd`) stores issue dependencies and Agent work records inside the project. The pinned official **1.4.0** release supports **embedded Dolt** by default; no shared SQL server or exposed database port is necessary. Full Docker also includes Dolt **2.7.5** for native maintenance/CLI use. Some upstream Go builds are server-only; prefer official embedded-capable release binaries. Do not confuse a JSONL export with the complete Beads database. Git push alone is not a guarantee that all native Beads data has been backed up.

Export/import the whole project through the project controls, including files, Git/Beads, metadata, full messages/events and project-owned durable native state. V2 session archives include subagents, tasks, file history, memory and supported Codex SQLite databases; import preserves native UUIDs while relocating workspace paths and database indexes. Host authentication/configuration, environment snapshots, runtime locks, diagnostic logs, regenerable global caches and external service state are excluded. Unknown native layouts/schemas fail explicitly until the adapter is updated, rather than silently dropping task state. Ordinary deletion is not secure erasure of Git/native database history. Imported projects receive independent identities and are not executed on import. Back up the complete library/data and the **separate CLI home securely** for disaster recovery; never publish that CLI-home backup. Stop active Agents and compilation before deleting a project or taking a filesystem backup.

## Beads project management

Inside a research project, click the **board icon immediately to the left of LaTeX editor** to open the floating **Beads project management** panel. It is available in both project and LaTeX views without switching editors or starting an Agent. The header names the current project; the panel only accesses that project's `.beads`, with no cross-project directory picker.

- **Board / list:** tasks are grouped into Open, In progress, Blocked, Deferred and Completed. Search titles, descriptions, IDs, assignees and labels; filter by status, type and priority. Ready follows native `bd ready`, rather than assuming every open issue is actionable. Dependency-blocked tasks appear in the Blocked column.
- **Create / edit:** set title, description, type, P0–P4 priority, assignee and labels. Open a task's detail pane to change its status, close or reopen it and save. The UI confirms successful writes; it never automatically retries a mutation.
- **Collaboration:** inspect dependencies, parent/child relationships and comments, add/remove blocking prerequisites and record progress comments. Agents and the GUI share the native Beads database; there is no separate task store.
- **Refresh / drafts:** tasks refresh roughly every ten seconds only while the panel and page are visible, or manually. Refreshes never replace task inputs. External changes prompt a reload before editing; closing or switching asks before discarding unsaved input. Reopen a task after a refresh to read its latest comments.
- **Scope:** no permanent deletion, cross-project aggregation, Git/Dolt push or automatic initialization. Missing CLI, uninitialized projects and unsupported database configurations show errors instead of a misleading empty board. Narrow screens switch between the board/list and detail pane; keyboard navigation and both themes are supported.

**Compatibility and collaboration limits:** the panel supports official bd 1.3.1–1.3.4 and 1.4.0 with a project-local embedded database; the pinned 1.4.0 is recommended. Custom YAML, redirects, shared servers and custom Git execution configuration are rejected explicitly, never rewritten automatically. After a CLI upgrade, back up and handle the project upgrade with native bd before editing in the GUI. Native blocker and assignee rules still apply to closing tasks; the GUI never forcibly takes over Agent work. On bd 1.4.0, scalar field updates and close/reopen additionally pass native `--if-revision` atomic checks, while label-only edits still rely on the pre-save revision check. Avoid simultaneous edits to the same task. See the [internal API](research-workspace-api.md#beads-任务面板) for the full supported scope.

Interaction references: [Bead Me Up, Scotty](https://github.com/brendan-appstart/bead-me-up-scotty) for board/detail organization and [Beadbox](https://github.com/beadbox/beadbox) for project-local task/dependency browsing. This is an independent implementation using EasyRead's existing vanilla JS, theme and HTTP service; no reference-project code, assets or services are copied or bundled.

## LaTeX editor

Open **LaTeX editor** in a project (`/workspaces?project=<id>&view=latex`). Its tree is scoped to `latex-workspace/`. First entry creates the directory and a minimal `main.tex` when it is empty. Existing sources are preserved. The project and LaTeX views share Agent sessions and references.

Choose the main `.tex` file relative to `latex-workspace/` and an engine: **pdfLaTeX**, **XeLaTeX** or **LuaLaTeX**. Main/engine settings persist in `latex-workspace/.easyread-latex.json`. LaTeX always autosaves and compilation waits for pending saves; there is no separate Save toolbar. The top settings button expands main-file, engine and font controls and closes on an outside click. Source text defaults to 12px, adjustable from 10–22px independently of reader typography and PDF zoom.

Local PDF.js workers render pages on demand (at most six canvases and two render jobs), with paging, zoom, fit-width, text selection, download and HTTP byte-range loading. A small button switches PDF/log views. With a SyncTeX-enabled build, use the source-locate button or Ctrl/⌘+Shift+Enter for forward search and double-click the PDF for inverse search. Recompile after source/PDF changes; previously built PDFs need one new compile to acquire mapping data.

Upload a LaTeX ZIP through the file tree: a single wrapper directory is removed and the main .tex file is detected. Same-name files require replacement confirmation; unrelated files stay intact and file/directory collisions are rejected. Imports never run scripts or compile automatically. Expanded archives are bounded to 128 MiB/10,000 entries.

Compilation runs asynchronously on the server: **three TeX passes**, with one **BibTeX or Biber** step after the first pass when the generated AUX/BCF requests a bibliography. The final two passes resolve citations and references. BibTeX supports local `.bib` files and local/installed `.bst` styles; Biber supports local BibTeX-format `.bib` resources. Missing bibliography tools or bibliography errors fail the build rather than displaying an incomplete PDF as success. Generated PDFs and logs/snapshot files stay in `latex-workspace/.easyread-build/<run-id>/`. A fresh build directory prevents an old PDF from being mistaken for a successful new build. Failed/cancelled builds never advertise the old PDF as their result. An interrupted service marks a running compilation as interrupted on reopening; it does not restart it. Only an explicit Compile action launches TeX.

Limits: two simultaneous builds per service; **120 seconds total** by default (`EASYREAD_TEX_TIMEOUT`, clamped to 5–600); 2 MiB captured compiler log; 128 MiB/10,000 source files; 64 MiB PDF/output budget. Linux additionally uses `prlimit` for per-process file-size, CPU and 2 GiB address-space limits when available. Symlink/special/hard-linked source files and traversal paths are rejected. The same time/log/output budget covers TeX and bibliography subprocesses; cancellation stops either. Only the current and two previous EasyRead-marked build directories are retained. Unmarked/user-created directories and older legacy snapshots are left untouched; remove those manually after all compiles stop if disk space is needed. Status/activity checks before first entry do not create `latex-workspace`; first entry still initializes an empty project without overwriting existing sources.

The compiler uses a restricted environment, paranoid TeX input/output settings, no shell escape, and LuaTeX `--nosocket`. `luaotfload/fontspec` reject `--safer`, so it is not used: **LuaLaTeX can execute embedded Lua with the service account’s file access**. Compile only inspected, trusted documents; disabling shell escape does not prohibit Lua filesystem access. Project `.latexmkrc` files are **not executed**. Packages that require shell execution (for example `minted`/externalization) are intentionally unavailable in this compiler. Bibliography controls are validated before execution: Biber runs with `--noconf`; remote resources, globs, external XML entities, foreign input drivers and filesystem-affecting BCF options are rejected. Keep bibliography data in this project's LaTeX directory. This fixed TeX → bibliography → TeX → TeX pipeline does not execute a complete project-controlled `latexmk` build graph. On source/desktop installations, install missing TeX packages beforehand; no unattended package installation is requested during a compile. These mitigations do not turn a full-permission, same-user Agent or a vulnerable TeX binary into an OS sandbox. Do not compile untrusted public uploads.

## Installation and diagnostics

| Distribution | Included | Additional setup |
| --- | --- | --- |
| Full Docker | Git, official bd + Dolt, TeX Live with all three engines/latexmk/Biber and common LaTeX/CJK packages, MCP Python runtime, Codex/Claude, ttyd | Sign into CLI; configure Git identity/remote; set access protection |
| Lite Docker | EasyRead/Python and MCP | External native tools are intentionally absent. Use full for the complete research environment; file editing/library access remains available with capability diagnostics |
| Desktop | Frozen Python service including MCP and the workspace adapter | Install Git, bd, TeX distribution and chosen Agent CLI on the host; restart EasyRead after changing PATH |
| Source | Python dependencies including MCP from `pip install -e .` | Install the same native tools in PATH; Node 22 is needed to rebuild editor/desktop assets |

From a source checkout (the helper is also copied beside the packaged backend):

```bash
# Read-only diagnostics: no subprocesses, downloads, login or repo initialization.
python scripts/install_workspace_deps.py --check
# Explicit install: official bd/Dolt binaries only, with SHA-256 verification.
python scripts/install_workspace_deps.py --install
# Add ~/.local/bin to PATH, then restart EasyRead.
```

The installer supports Linux/macOS amd64/arm64 and Windows amd64 for the default Dolt release. Windows arm64 users should use an upstream-supported Dolt package/emulation setup. `--prefix` selects a different installation prefix. It does not install system packages, edit shell profiles, initialize a development repository or alter authentication. Downloads respect `HTTPS_PROXY` and retry boundedly. Package-manager commands are printed for review; TeX can require several GB.

**Debian/Ubuntu:**

```bash
sudo apt-get update
sudo apt-get install -y git texlive-latex-base texlive-latex-recommended \
  texlive-latex-extra texlive-fonts-recommended texlive-xetex texlive-luatex \
  texlive-lang-chinese texlive-bibtex-extra latexmk biber
```

**macOS:** `brew install git beads dolt` and `brew install --cask mactex-no-gui`. Make `/Library/TeX/texbin` visible to EasyRead. **Windows:** `winget install Git.Git` and `winget install MiKTeX.MiKTeX`; use MiKTeX Console to install/update required packages before compiling. Install bd/Dolt with the helper or [upstream packages](https://github.com/gastownhall/beads/blob/v1.4.0/docs/getting-started/installation.md). Use the [Codex](https://developers.openai.com/codex/cli/) or [Claude Code](https://code.claude.com/docs/en/setup) installation/login instructions. Restart the desktop app/service after installation.

For nonstandard TeX locations, server-owned environment variables `EASYREAD_TEX_PDFLATEX`, `EASYREAD_TEX_XELATEX` and `EASYREAD_TEX_LUALATEX` accept executable paths, not shell commands. `EASYREAD_TEX_BIBTEX` and `EASYREAD_TEX_BIBER` similarly override the bibliography executable paths. The UI still accepts only the three TeX engine names. Missing executables are reported; a green path probe alone does not prove the distribution has the packages your paper needs.

## Deployment, upgrades and verification

Use the [full Docker guide](docker.en.md). `.env.example` and Compose expose `BEADS_VERSION=1.4.0`, `DOLT_VERSION=2.7.5`, `DOLT_SHA256` (required for another Dolt release) and `EASYREAD_TEXLIVE_PACKAGES` (APT package list; `package=version` pins work if the repository retains them). Existing Codex/Claude version controls remain separate. Full images install their native platform binaries through official npm packages with npm integrity verification; `CLAUDE_CODE_VERSION` accepts stable/latest or a pinned version. `easyread-cli update` supports both npm and existing standalone installations without changing authentication directories. The root Dockerfile also accepts `PYTHON_IMAGE`/`NODE_IMAGE` for explicit base-image pins. The native installer verifies the bd release checksum manifest and pinned/per-override Dolt checksums and preserves upstream license notices. No app version bump is needed to test an adapter against another dependency release.

Changing native prerequisites requires rebuilding the **root full Dockerfile**, not the code-only `docker/Dockerfile.app` path. That path checks for the new runtime and fails rather than silently reusing an old CLI-only image. Data and CLI-home volumes persist; dependency rebuilds do not replace user login files. Never use `docker compose down -v` as an upgrade command.

Before a Beads upgrade, read the [upstream upgrade guide](https://github.com/gastownhall/beads/blob/v1.4.0/docs/getting-started/installation.md#updating-bd), make a full `.beads/` backup and test a disposable copy. Upgrading existing stores to bd 1.4.0 requires an explicit one-way schema migration that cannot be downgraded; EasyRead does not automatically run upstream migration/hook installers when opening or importing projects. TeX upgrades should recheck the same paper under all chosen engines. UI editor dependencies are built separately; no Aldine/TeXlyre service is required.

```bash
python -m unittest discover -s tests -p test_workspace_latex.py -v
# Inside a freshly built full image, using temporary projects and HOME only:
python /usr/local/bin/easyread-check-workspace-runtime
python /usr/local/bin/easyread-check-workspace-runtime --adapter
```

The full Docker build runs those real native/adapter smoke checks, including `bd init/create/list`, all three TeX engines, PDFs and diagnostic lines, plus actual bibliography text extracted from BibTeX/Biber PDFs through the async adapter. Unit tests labelled **MOCK** exercise subprocess control and safety logic but are not evidence of a real TeX installation. Desktop packages still need native-platform installation/PATH and compilation validation; a Linux image does not establish Windows/macOS acceptance.

## Upstream references

Design references: [Aldine](https://github.com/trahloff/Aldine) (persistent project build outputs and line diagnostics) and [TeXlyre](https://github.com/TeXlyre/texlyre) (source/PDF panels and editor feedback). Both are **AGPL-3.0**; no source/assets from either are copied or bundled here. EasyRead's server compiler is an independent adapter, not either project's compiler service or WASM engine. [Beads](https://github.com/gastownhall/beads) is MIT; [Dolt](https://github.com/dolthub/dolt) is Apache-2.0; TeX Live packages retain their individual licenses. See also [TeX Live documentation](https://www.tug.org/texlive/doc.html) and [LuaTeX options](https://manpages.debian.org/bookworm/texlive-binaries/luatex.1.en.html).
