# BuildToPost — Technical Requirements Document

## 📊 Document Overview
This TRD specifies the technical implementation for BuildToPost, a cross-platform Python CLI tool. It is written to be directly buildable by AI coding tools (Claude, Cursor, Antigravity) — every component name, field name, and API call is exact and final. No ambiguity is left for the build step to resolve.

**Cross-platform note**: since the tool must run on macOS, Linux, and Windows identically, every library choice below was picked specifically because it has first-class cross-platform support with no OS-specific branching required in application code.

## 🏗️ System Architecture

```
┌─────────────────┐
│   Terminal       │  user runs `buildtopost` in a project directory
│   (CLI entry)     │
└────────┬─────────┘
         │
         ▼
┌─────────────────┐      reads files, respects
│  Project Scanner │◄──── exclusion rules & secret
│  (local, no net) │      redaction patterns
└────────┬─────────┘
         │  scanned profile (text)
         ▼
┌─────────────────┐      OpenAI-compatible request
│  OmniRoute        │◄──── to local gateway
│  (localhost:20128)│      (routes to connected provider)
└────────┬─────────┘
         │  draft text
         ▼
┌─────────────────┐
│  Review Loop      │  y / r / n prompt in terminal
│  (local, no net)  │
└────────┬─────────┘
         │  approved draft
         ▼
┌─────────────────┐      ugcPosts endpoint,
│  LinkedIn API     │◄──── token from OS keyring
│  (api.linkedin.com)│
└──────────────────┘
```

Local state (`.buildtopost/state.json`) sits alongside the scanner and review loop, written after each stage completes, independent of network calls succeeding.

## 🛠️ Technology Stack

| Component | Technology | Why This Choice |
|---|---|---|
| Language | Python 3.10+ | Cross-platform, best-supported by AI coding tools, native everywhere |
| CLI framework | **Typer** | Modern, type-hint driven, built on Click's proven internals, auto-generates help text, very well understood by current AI coding tools |
| Terminal output | **Rich** | Cross-platform colored/formatted terminal output (works identically on Windows/macOS/Linux terminals), used for draft display and prompts |
| Packaging/install | **pipx** + `pyproject.toml` (PEP 621) | Standard modern Python packaging; `pipx install git+<url>` works cross-platform without polluting global site-packages |
| Credential storage | **keyring** | Abstracts OS Keychain (macOS) / Credential Manager (Windows) / Secret Service (Linux) behind one identical API — exactly matches the "works on all OS" requirement |
| HTTP client | **httpx** | Modern, cross-platform, sync and async both supported if needed later |
| Git interaction | Python `subprocess` calling system `git` | No extra dependency; every dev machine already has git; avoids GitPython's extra complexity for a read-only `log` call |
| Token counting | **tiktoken** | Standard, fast, works fully offline once model downloaded |
| Config/state validation | **Pydantic v2** | Type-safe config and state file parsing, catches malformed state early, well understood by AI tools |
| Config file format | **TOML** (`buildtopost.toml`) | Native to Python packaging ecosystem (same format as `pyproject.toml`), human-editable, no extra parser dependency (built into Python 3.11+ `tomllib`, `tomli` backport for 3.10) |

## 🗄️ Local State Schema
No database — all state is local JSON, stored per-project at `<project_root>/.buildtopost/state.json`.

**File: `.buildtopost/state.json`**
| Field | Type | Description |
|---|---|---|
| `stage` | string | One of: `"scanned"`, `"stack_confirmed"`, `"drafted"`, `"posted"` |
| `scanned_profile` | string | The extracted project profile text (PRD/README/manifest/git-log/signatures combined) |
| `detected_stack` | string | One-line stack summary shown at confirmation step |
| `draft_text` | string | Current draft (latest version if rewrites occurred) |
| `draft_history` | array of strings | Previous draft versions, in order, for rewrite context |
| `created_at` | string (ISO 8601) | Timestamp of first scan |
| `updated_at` | string (ISO 8601) | Timestamp of last stage update |

**File: `~/.buildtopost/config.toml`** (global, not per-project)
| Field | Type | Description |
|---|---|---|
| `omniroute_base_url` | string | Default `"http://localhost:20128/v1"` |
| `draft_model` | string | Model name used for full draft generation |
| `confirm_model` | string | Model name used for cheap stack-confirmation step |
| `max_files_scanned` | integer | Default `300` |
| `max_file_size_bytes` | integer | Default `512000` (500KB) |
| `excluded_dirs` | array of strings | Default list: `.git`, `node_modules`, `venv`, `.venv`, `dist`, `build`, `__pycache__` |

**Keyring entries** (not files — via `keyring` library)
| Service name | Username | Stores |
|---|---|---|
| `buildtopost-linkedin` | `access_token` | LinkedIn OAuth access token |
| `buildtopost-linkedin` | `refresh_token` | LinkedIn OAuth refresh token |
| `buildtopost-linkedin` | `token_expiry` | ISO 8601 expiry timestamp |

## 🔌 API Design

**Internal functions**

| Function | Purpose | Input | Output |
|---|---|---|---|
| `scan_project(path: str)` | Walk project dir, extract PRD/README/manifests/git-log/signatures, apply exclusions and redaction | project root path | `scanned_profile: str`, `detected_stack: str` |
| `redact_secrets(text: str)` | Strip secret-pattern matches from any extracted text | raw text | redacted text |
| `count_tokens(text: str, model: str)` | Determine if content fits in one call or needs summarization fallback | text, model name | integer token count |
| `generate_draft(profile: str, feedback: str \| None)` | Call OmniRoute to produce or revise a draft | scanned profile, optional rewrite feedback + previous draft | `draft_text: str` |
| `confirm_stack(detected_stack: str)` | Print detected stack, capture y/e/n input | detected stack string | confirmed boolean or edited string |
| `review_draft(draft_text: str)` | Print draft, capture y/r/n input, loop on `r` | draft text | final action: `"post"`, `"cancel"`, or feedback string to loop again |
| `post_to_linkedin(draft_text: str)` | Send approved draft to LinkedIn `ugcPosts` endpoint | final draft text | success boolean, post URL or error |
| `save_state(state: dict)` | Persist current stage to `.buildtopost/state.json` | state dict | none (writes file) |
| `load_state()` | Load existing state on startup, if present | none | state dict or `None` |
| `check_token_status()` | Validate stored LinkedIn token, used by `buildtopost status` | none | valid boolean, expiry info |

**External API calls**

| Call | Endpoint | Purpose |
|---|---|---|
| OmniRoute chat completion | `POST {omniroute_base_url}/chat/completions` | Draft generation and rewrites (OpenAI-compatible request/response shape) |
| LinkedIn post | `POST https://api.linkedin.com/v2/ugcPosts` | Publish approved draft, scope `w_member_social` |
| LinkedIn OAuth token | `POST https://www.linkedin.com/oauth/v2/accessToken` | Initial auth and refresh flow |

## 🔒 Security & Rate Limiting
- **Secrets never leave the machine unredacted**: `.env*` files are excluded from scanning entirely (never opened); all other extracted text passes through `redact_secrets()` before being sent to OmniRoute — pattern list includes generic `key=`/`token=`/`secret=` assignments, `sk-` prefixed strings, AWS-style key patterns (`AKIA[0-9A-Z]{16}`)
- **Credential storage**: LinkedIn tokens exclusively via `keyring` — never written to any file, never logged, never included in `state.json`
- **Private repo access**: since the repo is private, `pipx install git+<url>` requires either an SSH-configured git remote (`git+ssh://git@github.com/...`) or a personal access token embedded in an HTTPS URL for install — SSH is the safer default and should be the documented install method
- **LinkedIn rate limit**: 100 API calls/day per user — irrelevant at 1–2 posts/week, no client-side throttling needed, but the tool should surface LinkedIn's rate-limit error message verbatim if it's ever hit rather than swallowing it
- **OmniRoute**: local, no external rate limit imposed by BuildToPost itself; any provider-side quota/fallback is handled by OmniRoute's own routing, not by this tool

## 🤖 AI Integration
- **Gateway**: OmniRoute, self-hosted, OpenAI-compatible endpoint, default `http://localhost:20128/v1`
- **Calls made**: standard `chat.completions` requests (model, messages, no special parameters required)
- **Two model roles**, both configurable in `config.toml`:
  - `draft_model` — used for actual post generation and rewrites, default to a mid/high-quality connected model
  - `confirm_model` — used only for the cheap stack-confirmation summary, any fast connected model
- **Fallback strategy**: if the OmniRoute call fails (connection refused, e.g. OmniRoute not running) — print a clear error: `"Could not reach OmniRoute at {base_url}. Is it running? Start it and retry."` — do not attempt a silent alternate provider, since OmniRoute itself is already the fallback/routing layer
- **Token budget**: `count_tokens()` checks scanned profile size before the draft call; if it exceeds a configurable threshold (default ~60k tokens), apply map-reduce summarization (per-file summary call, then a final call over the summaries) rather than sending raw content in one call

## 🚀 Deployment Strategy
1. Initialize a private GitHub repository for the project
2. Structure the project as a standard installable Python package: `pyproject.toml` with `[project.scripts]` entry point mapping `buildtopost` to the CLI's main function
3. Develop and test locally via `pip install -e .` (editable install) inside a virtual environment
4. Once stable, commit and push to the private repo
5. Set up SSH access to the private repo on the target machine (`ssh-keygen` + deploy key or personal SSH key already tied to GitHub account)
6. Install globally via `pipx install git+ssh://git@github.com/<user>/buildtopost.git`
7. Run `buildtopost auth` once to complete LinkedIn OAuth and populate keyring
8. Run `buildtopost config` to confirm/set OmniRoute endpoint and model names (or accept defaults)
9. For future updates: `pipx upgrade buildtopost` after pushing new commits, or `pipx reinstall buildtopost` if the entry point itself changed

## 📊 Performance Requirements
- Project scan (excluding LLM calls) should complete in under 5 seconds for a typical project (under 300 files, under 500KB total after exclusions)
- Stack-confirmation LLM call: no hard latency requirement, but should use the fastest connected model since it's a low-stakes summary
- Draft generation: acceptable up to ~15-20 seconds given a full profile is being reasoned over; no streaming required for v1 (full response printed once complete)
- Tool must not hang indefinitely on a network failure — all external calls (OmniRoute, LinkedIn) require an explicit timeout (recommend 30s) with a clear timeout error message, not a silent freeze

## 💰 Cost Estimate
Not applicable in the traditional per-user sense — single user, local tool. Actual recurring costs:
- **OmniRoute itself**: free, self-hosted, no cost
- **LLM provider cost** (via whichever provider OmniRoute routes to): scales with usage — at 1-2 posts/week with 0-2 rewrites each, this is a small number of calls/month; cost depends entirely on which provider/model is connected in OmniRoute (free-tier providers available bring this to $0, paid providers would run a few cents per draft at most given typical project-profile sizes)
- **LinkedIn API**: free, no cost, standard `w_member_social` scope has no billing attached
- **GitHub private repo**: free under standard GitHub plans for personal use
- **Total expected recurring cost: $0/month**, unless the user deliberately connects a paid-only model in OmniRoute

## 📋 Development Checklist

**Phase 1 — Core scan + draft**
- [ ] Set up `pyproject.toml`, package skeleton, Typer entry point (`buildtopost --help` works)
- [ ] Implement exclusion-aware directory walker
- [ ] Implement PRD/TRD/README/manifest detection and full-text extraction
- [ ] Implement git log extraction via `subprocess`
- [ ] Implement `redact_secrets()` with the full pattern list
- [ ] Implement `count_tokens()` and the size-ceiling/file-cap logic
- [ ] Implement signature extraction fallback (regex-based, central files only)
- [ ] Implement OmniRoute client (`httpx` call to `/chat/completions`)
- [ ] Wire scan → draft generation → print to terminal (no posting/auth yet)
- [ ] Manually test against 3+ real, varied projects

**Phase 2 — Review loop + LinkedIn posting**
- [ ] Implement stack-confirmation prompt (Rich-formatted)
- [ ] Implement y/r/n review loop with rewrite feedback handling
- [ ] Implement `buildtopost auth` command (LinkedIn OAuth browser flow)
- [ ] Implement `keyring`-based token storage/retrieval
- [ ] Implement `post_to_linkedin()` against `ugcPosts`
- [ ] Test full flow end-to-end with a real (test) LinkedIn post

**Phase 3 — Resilience**
- [ ] Implement `save_state()` / `load_state()` after each stage
- [ ] Implement resume-on-restart logic
- [ ] Implement specific error handling: token expiry, network timeout, OmniRoute unreachable
- [ ] Implement `buildtopost status` command

**Phase 4 — Polish**
- [ ] Implement `buildtopost config` command
- [ ] Clean up Rich-based terminal formatting for all prompts/output
- [ ] Write install/setup README for the tool itself
- [ ] Final pass: confirm private-repo `pipx install git+ssh://...` works on a clean machine

## 🎯 Technical Success Criteria
- `pipx install git+ssh://git@github.com/<user>/buildtopost.git` succeeds on macOS, Linux, and Windows (WSL or native) without manual dependency fixes
- A full run (`buildtopost` → confirm → draft → review → post) completes with zero unhandled exceptions across 3+ varied test projects
- A deliberately-planted fake secret in a test project never appears in any LLM-bound text or terminal output
- Killing the process mid-run (after scan, before post) and re-running resumes without re-scanning
- Token expiry produces the documented clear message, not a stack trace, and `buildtopost status` correctly reflects expired state
