# BuildToPost

> Turn a finished project into a LinkedIn post in one command.

```
buildtopost
```

Run this from any completed project directory. It scans your project (PRD/TRD → README → dependencies → git history), drafts a LinkedIn post using an LLM, lets you review/rewrite it in the terminal, then posts directly to your LinkedIn profile.

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Install](#install)
3. [First-Time Setup](#first-time-setup)
   - [Step 1 — Set up OmniRoute](#step-1--set-up-omniroute)
   - [Step 2 — Set up LinkedIn](#step-2--set-up-linkedin)
   - [Step 3 — Configure BuildToPost](#step-3--configure-buildtopost)
4. [Usage](#usage)
5. [Commands](#commands)
6. [How it works](#how-it-works)
7. [Privacy & Security](#privacy--security)

---

## Prerequisites

- Python 3.10+
- [pipx](https://pipx.pypa.io/) (`pip install pipx && pipx ensurepath`)
- [git](https://git-scm.com/) (optional — for richer git-history context)
- An AI provider API key (OpenAI, Anthropic, Gemini, etc.)

---

## Install

**From the private GitHub repo (recommended):**

```bash
pipx install git+ssh://git@github.com/<your-username>/buildtopost.git
```

> Make sure your SSH key is configured for GitHub first (`ssh -T git@github.com`).

**Locally for development:**

```bash
cd /path/to/BuildToPost
pip install -e .
```

---

## First-Time Setup

### Step 1 — Set up OmniRoute

OmniRoute is a lightweight local gateway that accepts your AI provider API key and exposes an OpenAI-compatible endpoint. BuildToPost talks to it at `http://localhost:20128/v1`.

**Install OmniRoute:**

```bash
pip install omniroute   # or: pipx install omniroute
```

**Configure it with your API key** (example with OpenAI):

```bash
omniroute config set openai.api_key sk-...your-key...
```

For Anthropic:
```bash
omniroute config set anthropic.api_key sk-ant-...your-key...
```

**Start OmniRoute** (run this in a separate terminal or as a background service):

```bash
omniroute start
# Listening on http://localhost:20128
```

> OmniRoute handles model routing, fallbacks, and token management. BuildToPost just calls it like any OpenAI-compatible API.

**Test it:**
```bash
curl http://localhost:20128/v1/models
```

You should see a JSON list of available models. Note their names — you'll use them in Step 3.

---

### Step 2 — Set up LinkedIn

You need a **LinkedIn Developer App** (free, takes ~5 minutes):

1. Go to **https://www.linkedin.com/developers/apps**
2. Click **"Create app"**
   - App name: anything (e.g. "BuildToPost")
   - LinkedIn page: your own profile page
   - App logo: optional
3. Under the **"Products"** tab → request access to **"Share on LinkedIn"**
   - This gives you the `w_member_social` scope
4. Under the **"Auth"** tab → find **"OAuth 2.0 settings"** → add this Redirect URL:
   ```
   http://localhost:8765/callback
   ```
5. Copy your **Client ID** and **Client Secret** from the Auth tab.

Now run:

```bash
buildtopost auth
```

It will ask for your Client ID and Client Secret, then open LinkedIn in your browser. Click **"Allow"** and the callback is captured automatically. Done — tokens are stored securely in your OS keychain.

> Tokens are valid for ~60 days. `buildtopost status` shows the expiry. Re-run `buildtopost auth` when expired.

---

### Step 3 — Configure BuildToPost

```bash
buildtopost config
```

Enter your model names (the names OmniRoute uses — check `omniroute list-models` or the `/v1/models` endpoint):

```
OmniRoute base URL    [http://localhost:20128/v1]: <Enter>
Draft model           [gpt-4o]: claude-3-5-sonnet-20241022
Confirm model         [gpt-4o-mini]: claude-3-haiku-20240307
```

Config is saved to `~/.buildtopost/config.toml` and you can edit it directly anytime.

---

## Usage

```bash
# Navigate to a finished project
cd ~/projects/my-cool-app

# Run buildtopost
buildtopost
```

The flow:
1. Scans your project (reads PRD/TRD → README → package manifests → git log)
2. Shows detected tech stack — confirm, edit, or skip
3. Generates a LinkedIn post draft using your LLM
4. Shows the draft — press `y` to post, `r` to rewrite, `n` to cancel
5. On `y`, posts directly to your LinkedIn profile

**Rewrite example:**
```
[r] → "make it punchier, mention the caching bug I fixed"
```
The tool regenerates with your feedback and shows the new draft. Repeat as many times as needed.

---

## Commands

| Command | Description |
|---|---|
| `buildtopost` | Main flow — scan, draft, review, post |
| `buildtopost [path]` | Run against a specific project directory |
| `buildtopost --rescan` | Ignore saved state and start a fresh scan |
| `buildtopost auth` | One-time LinkedIn OAuth setup |
| `buildtopost config` | Configure OmniRoute URL and model names |
| `buildtopost status` | Check LinkedIn token validity |

---

## How it works

**Scan priority order:**
1. `PRD.md`, `TRD.md`, `spec.md`, `requirements.md` (any case) — read in full as primary source of intent
2. `README.md` — read in full
3. `package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, etc. — for stack detection
4. Git log — for project narrative
5. Code signatures (function/class names from central files) — only as a fallback

**Excluded always:** `.git`, `node_modules`, `venv`/`.venv`, `dist`, `build`, `__pycache__`, `.env*` files, binaries, files over 500KB.

**Secret redaction:** All extracted text is redacted of API key patterns, `sk-` prefixed strings, AWS key formats, bearer tokens, and `key=`/`token=`/`secret=` assignments before anything is sent to the LLM.

**Resumable:** State is saved to `.buildtopost/state.json` after each stage. If the tool crashes or your network drops, re-running picks up from where it left off.

---

## Privacy & Security

- `.env*` files are **never read**
- All extracted content is **redacted** of secret patterns before reaching the LLM
- LinkedIn tokens are stored in your **OS keychain** (macOS Keychain, Windows Credential Manager, Linux Secret Service) — never in any file
- No telemetry — data goes only to OmniRoute (your local LLM gateway) and LinkedIn (when you approve a post)
- Drafts are stored locally at `.buildtopost/state.json` — this directory is auto-gitignored

---

## Updating

```bash
pipx upgrade buildtopost
```

Or if the entry point changed:
```bash
pipx reinstall buildtopost
```
