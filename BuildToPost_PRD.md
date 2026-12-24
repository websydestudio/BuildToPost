# BuildToPost — Product Requirements Document

## 📊 Project Overview
BuildToPost is a personal CLI tool that turns a finished coding project into a LinkedIn post, with minimal manual effort. Run one command inside a completed project's folder; the tool scans the project, drafts a post, and — after a quick terminal review — posts it directly to LinkedIn.

**Problem it solves**: The builder ships 1–2 projects a week but consistently forgets or skips posting about them on LinkedIn. The gap isn't motivation — it's friction. This tool removes the friction between "project done" and "post published."

**Solo user, solo developer.** No multi-user considerations, no auth beyond the builder's own LinkedIn account, no onboarding flow.

## 🎯 Product Vision
A single command, run from any finished project's directory, produces a publish-ready LinkedIn post grounded in what was actually built — using PRDs/TRDs, README, git history, and code structure as source material — with the user staying the final gate before anything goes live.

## 👤 Target User
The builder themselves. Not a general-purpose product — no persona work needed beyond: someone who ships frequently, uses AI-assisted IDEs (e.g. Antigravity), often writes a PRD/TRD before building, and wants visibility on LinkedIn without manual write-up overhead.

## ✨ Core Features

1. **Global CLI install**
   - Installable via `pipx install git+<repo-url>` (or `pipx install .` locally)
   - Registers a `buildtopost` command usable from any directory
   - No PyPI publishing required for v1

2. **Project scan (run in target project's root directory)**
   - Detects and reads, in priority order:
     1. PRD/TRD files (`PRD.md`, `TRD.md`, `spec.md`, `requirements.md` — case-insensitive match) — read in full, treated as primary source of intent/scope
     2. `README.md` — read in full
     3. Manifest files (`package.json`, `requirements.txt`, `pyproject.toml`, `Cargo.toml`, `go.mod`, etc. — whichever exist) — for stack detection
     4. Git log (`git log --oneline`, full log if repo has < 200 commits) — for project narrative, skipped gracefully if not a git repo
     5. File tree + lightweight regex-based signature extraction (function/class names) from up to 3 "central" files (largest file, or file touched by the most commits) — only used to fill gaps if PRD/TRD/README don't cover enough
   - Skips: `.git`, `node_modules`, `venv`/`.venv`, build/dist output folders, binaries, images, lockfiles
   - Hard exclusion + regex redaction pass for secrets (`.env*` files never read; patterns like `api_key=`, `sk-`, AWS key formats redacted from any content before it reaches the LLM)
   - Hard size ceiling: skips any individual file over 500KB and caps total files scanned at 300, printing a warning if content was skipped

3. **Stack confirmation step**
   - Before generating the full draft, prints a one-line detected summary (e.g. "Detected: Python, FastAPI, PostgreSQL")
   - Prompts: `[y]` confirm / `[e]` edit / `[n]` skip confirmation and proceed anyway
   - Purpose: catch scanner misreads before spending a full generation on a wrong premise

4. **Draft generation (via any OpenAI-compatible LLM API)**
   - Sends scanned project profile to the configured OpenAI-compatible endpoint (e.g. Groq, Google Gemini, OpenRouter, or local Ollama)
   - Tone is inferred per project by the LLM (not fixed), based on what the project itself suggests
   - Model name is a config value, not hardcoded — default to a mid/high-quality connected model for the draft call, any connected model for the stack-confirmation call

5. **Review loop (terminal-only)**
   - Prints the generated draft in full
   - Prompts: `[y]` post / `[r]` rewrite / `[n]` cancel
   - `[r]` prompts for free-text feedback (e.g. "less formal", "mention the caching bug"), sends feedback + previous draft back to the LLM, generates a new draft, loops back to this same prompt
   - Loop has no hard iteration cap — user exits via `y` or `n`

6. **LinkedIn posting**
   - One-time OAuth setup (manual, browser-based, user-guided): register LinkedIn developer app, enable "Share on LinkedIn" product, complete initial authorization
   - Access + refresh tokens stored via OS credential manager (`keyring` library) — never in a plaintext file
   - On `[y]` in review loop, posts via LinkedIn's `ugcPosts` API endpoint (`w_member_social` scope) to the user's personal profile
   - Detects auth/token-expired errors specifically and prints a clear re-auth instruction rather than a generic failure
   - `buildtopost status` command checks current token validity on demand

7. **Resumable state**
   - Scan result and generated draft are saved to disk after each stage completes (e.g. `.buildtopost/state.json` in the project folder)
   - On crash or network failure, next run resumes from the last completed stage rather than rescanning from zero

## 📱 Screen Inventory
N/A — this is a CLI tool. All interaction happens through terminal prompts:
- Stack confirmation prompt
- Draft display + review prompt (y/r/n)
- Rewrite feedback input (free text)
- Status output (`buildtopost status`)
- Error/re-auth messages

## 🔄 Key User Flows

**Flow 1 — Standard post**
1. User finishes a project, runs `buildtopost` from the project's root directory
2. Tool scans project (PRD/TRD → README → manifests → git log → signatures as fallback)
3. Tool prints detected stack summary, user confirms (`y`)
4. Tool generates draft via the configured LLM API, prints it in full
5. User reviews, types `y`
6. Tool posts to LinkedIn, confirms success in terminal

**Flow 2 — Rewrite loop**
1–4. Same as above
5. User types `r`, enters feedback text (e.g. "make it punchier")
6. Tool regenerates draft with feedback + previous draft as context, prints new draft
7. Repeat step 5–6 as many times as needed
8. User types `y` to post, or `n` to cancel entirely

**Flow 3 — Token expired**
1. User runs `buildtopost`, completes scan and draft, approves with `y`
2. LinkedIn API call fails with an auth error
3. Tool detects this specific error type, prints: "Your LinkedIn session expired. Run `buildtopost auth` to re-authenticate, then re-run this command — your draft has been saved."
4. Draft remains in `.buildtopost/state.json`; next run picks up from the saved draft instead of rescanning

**Flow 4 — First-time setup**
1. User installs via `pipx install git+<repo-url>`
2. User runs `buildtopost auth` (guided one-time LinkedIn OAuth flow, opens browser)
3. User runs `buildtopost config` to choose an LLM provider preset, API key, and model names
4. Ready to use `buildtopost` in any project going forward

## 📊 Success Metrics
This is a personal tool, so "success" is functional, not growth-based:
- Zero missed posts for projects actually run through the tool (if `buildtopost` is run, a post reliably either goes out or fails with a clear, actionable message — never silently)
- Draft quality good enough that most posts require 0–1 rewrite loops, not 3+
- No secrets or sensitive data ever appear in a generated draft
- Tool survives a crash/network failure without losing scan or draft progress
- Re-auth friction stays to "run one command every ~60 days," not a repeated blocker

## 🚫 Out of Scope (v1)
- Any platform other than LinkedIn (no Twitter/X, no Medium, no dev.to — LinkedIn-only, not designed for extensibility to other platforms in v1)
- Scheduling/queuing posts for a future date/time — posting is immediate on approval only
- Automatic triggering (e.g. on git push, on repo creation) — v1 is manual command invocation only
- Multi-user support, accounts, or any auth beyond the single user's own LinkedIn login
- A GUI or web-based approval interface — terminal-only review
- Analytics on post performance (likes, views, etc.)
- Support for parsing every possible language deeply (e.g. full AST parsing per language) — v1 uses manifest files + lightweight regex-based signatures, language-agnostic but not deeply language-aware
- Image/media attachment to posts

## 🎯 Development Phases

**Phase 1 — Core scan + draft (no posting yet)**
- Package skeleton with `pipx`-installable entry point
- Directory scanner with exclusion rules, secret redaction, size limits
- PRD/TRD/README/manifest/git-log extraction logic
- OpenAI-compatible LLM client integration for draft generation
- Terminal output of a draft (no posting, no auth yet) — validates scan + draft quality first

**Phase 2 — Review loop + LinkedIn posting**
- Stack confirmation prompt
- y/r/n review loop with rewrite feedback handling
- LinkedIn OAuth setup flow (`buildtopost auth`)
- Posting integration via `ugcPosts` endpoint
- Token storage via `keyring`

**Phase 3 — Resilience**
- State persistence after each stage (`.buildtopost/state.json`)
- Resume-from-last-stage on crash/failure
- Specific error handling for token expiry, rate limits, network failures
- `buildtopost status` command

**Phase 4 — Polish**
- `buildtopost config` command for model/endpoint settings
- Clearer terminal formatting for draft display
- README + setup guide for the tool itself

## 🔐 Privacy & Safety
- `.env*` and common secret-file patterns are never read into memory for LLM context
- Regex-based redaction pass on all extracted content (API key patterns, AWS key formats, generic token patterns) before anything is sent to the LLM provider
- LinkedIn tokens stored via OS credential manager (`keyring`), never in plaintext files or committed to any repo
- No telemetry, no data sent anywhere except: the configured LLM provider (for draft generation) and LinkedIn (for posting) — both user-initiated, user-approved actions
- Drafts stored locally as plain files (low sensitivity, informational only)

## ✅ Definition of Done (v1)
- [ ] `pipx install git+<repo-url>` installs `buildtopost` globally, runnable from any directory
- [ ] Running `buildtopost` in a project folder produces a scan-based draft without errors on at least 3 different real projects (varied languages/structures)
- [ ] Secrets are verifiably never present in generated drafts (tested against a project with a dummy `.env`/API key)
- [ ] Stack confirmation step correctly reflects the actual tech stack on test projects
- [ ] Rewrite loop (`r`) successfully incorporates feedback into a revised draft
- [ ] Approved draft (`y`) successfully posts to the user's LinkedIn profile
- [ ] Token expiry is handled with a clear, actionable message — not a stack trace
- [ ] A killed/interrupted run resumes from the last completed stage on next invocation
- [ ] `buildtopost status` accurately reports auth validity

## 🎨 Design System
N/A — CLI tool, no visual UI. Terminal output conventions only:
- Clear section headers in output (e.g. `--- Detected Stack ---`, `--- Draft ---`)
- Errors prefixed distinctly (e.g. `[ERROR]`) and always paired with a next-step instruction
- Confirmation prompts always show the exact key to press (`[y/r/n]`), never open-ended guessing
