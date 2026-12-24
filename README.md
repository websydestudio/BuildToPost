# BuildToPost

> Turn a finished project into a LinkedIn post in one command.

```
b2p
```

Run this from any completed project directory. It scans your project (PRD/TRD → README → dependencies → git history), drafts a LinkedIn post using any OpenAI-compatible LLM API, lets you review/rewrite it in the terminal, then posts directly to your LinkedIn profile.

![BuildToPost CLI Demo](assets/demo.png)

---

## Table of Contents

1. [Install](#install)
2. [Quick Setup (3 Steps)](#quick-setup-3-steps)
3. [Usage](#usage)
4. [Commands](#commands)
5. [How it works](#how-it-works)
6. [Privacy & Security](#privacy--security)
7. [Roadmap (Next Version)](#roadmap-next-version)

---

## Install

```bash
pipx install git+https://github.com/websydestudio/BuildToPost.git
```

*(Don't have `pipx`? Install it with `pip install pipx && pipx ensurepath`. Requires Python 3.10+ and optionally `git`.)*

**For local development:**

```bash
git clone https://github.com/websydestudio/BuildToPost.git
cd BuildToPost
pip install -e .
```

> **Tip:** Using an AI coding assistant like **Antigravity** or **Claude Code** is generally preferred for faster setup, configuration, and debugging.

---

## Quick Setup (3 Steps)

### 1. Get a Free LLM API Key

BuildToPost works with **any OpenAI-compatible `/chat/completions` API**:

| Provider | Get API Key | Base URL | Suggested Model |
|---|---|---|---|
| **Google Gemini** | https://aistudio.google.com/apikey | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-3.5-flash-lite` |
| **Groq** | https://console.groq.com/keys | `https://api.groq.com/openai/v1` | `openai/gpt-oss-120b` |
| **OpenRouter** | https://openrouter.ai/keys | `https://openrouter.ai/api/v1` | `meta-llama/llama-3.3-70b-instruct:free` |
| **Ollama** *(local, free)* | https://ollama.com | `http://localhost:11434/v1` | `llama3.2` |
| **Custom** | Your provider | Any `/v1` OpenAI-compatible URL | Any model name |

---

### 2. Configure BuildToPost

Run the interactive setup wizard:

```bash
b2p config
```

Choose your provider (e.g., `2` for Google Gemini), press **Enter** to accept the prefilled base URL and models, and paste your API key.

**Or configure Google Gemini directly in one terminal command** (after running `b2p config` once or creating `~/.buildtopost/config.toml` — keeps your saved API key):

```bash
python3 -c '
import pathlib, re
p = pathlib.Path.home() / ".buildtopost/config.toml"
text = p.read_text()
text = re.sub(r"^api_base_url = .*", "api_base_url = \"https://generativelanguage.googleapis.com/v1beta/openai\"", text, flags=re.M)
text = re.sub(r"^draft_model = .*", "draft_model = \"gemini-3.5-flash-lite\"", text, flags=re.M)
text = re.sub(r"^confirm_model = .*", "confirm_model = \"gemini-3.5-flash-lite\"", text, flags=re.M)
p.write_text(text)
print("Updated ~/.buildtopost/config.toml")
'
```

> **Note:** Google AI Studio's root URL is `https://generativelanguage.googleapis.com`, but OpenAI-compatible clients require `/v1beta/openai` at the end.

---

### 3. Connect LinkedIn (One-Time)

1. Go to **https://www.linkedin.com/developers/apps** → **Create app**
2. Under **Products**, request **"Share on LinkedIn"** and **"Sign In with LinkedIn using OpenID Connect"**
3. Under **Auth → OAuth 2.0 settings**, add Redirect URL:
   ```
   http://localhost:8765/callback
   ```
4. Copy your **Client ID** and **Client Secret**, then run:
   ```bash
   b2p auth
   ```
   Click **Allow** in the browser window that opens. Tokens are stored in your OS keychain (~60 days validity).

---

## Usage

```bash
# Navigate to a finished project
cd ~/projects/my-cool-app

# Run b2p
b2p
```

The flow:
1. Scans your project (reads PRD/TRD → README → package manifests → git log)
2. Shows detected tech stack — confirm (`y`), edit (`e`), or skip (`n`)
3. Generates a LinkedIn post draft using your configured LLM
4. Shows the draft — press `y` to post, `a` to add a line, `r` to rewrite, `n` to cancel
5. On `y`, optionally attach image(s) (`.png`, `.jpg`, `.jpeg`, `.gif`, up to 9) or a single video (`.mp4`, `.mov`, `.avi`, `.wmv`) by pasting/dragging file path(s), or press Enter to post text-only
6. Uploads any attached media and posts directly to your LinkedIn profile

*(Note: LinkedIn does not allow mixing images and videos in a single post.)*

**Rewrite example:**
```
[r] → "make it punchier, mention the caching bug I fixed"
```
The tool regenerates with your feedback and shows the new draft. Repeat as many times as needed.

---

## Commands

| Command | Description |
|---|---|
| `b2p` | Main flow — scan, draft, review, post |
| `b2p --path <dir>` | Run against a specific project directory (`-p`) |
| `b2p --rescan` | Ignore saved state and start a fresh scan (`-r`) |
| `b2p auth` | One-time LinkedIn OAuth setup |
| `b2p config` | Choose LLM provider preset, API key, and model names |
| `b2p status` | Check LinkedIn token validity and active LLM config |

---

## How it works

**Scan priority order:**
1. `PRD.md`, `TRD.md`, `spec.md`, `requirements.md` (any case) — read in full as primary source of intent
2. `README.md` — read in full
3. `package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, etc. — for stack detection
4. Git log — for project narrative
5. Public GitHub & production links — automatically detects the GitHub repository URL (via `gh` CLI when logged in, or `git remote` + GitHub API) **only if the repository visibility is `PUBLIC`** (private repos are never included), plus any configured production/homepage URL, and includes them in the LinkedIn draft
6. Code signatures (function/class names from central files) — only as a fallback

**Excluded always:** `.git`, `node_modules`, `venv`/`.venv`, `dist`, `build`, `__pycache__`, `.env*` files, binaries, files over 500KB.

**Secret redaction:** All extracted text is redacted of API key patterns (`sk-`, `ant-`, `gsk_`, `AIza`, AWS keys, GitHub PATs), bearer tokens, and `key=`/`token=`/`secret=` assignments before anything is sent to the LLM.

**Resumable:** State is saved to `.buildtopost/state.json` after each stage. If the tool crashes or your network drops, re-running picks up from where it left off.

---

## Privacy & Security

- `.env*` files are **never read**
- All extracted content is **redacted** of secret patterns before reaching the LLM
- LinkedIn tokens are stored in your **OS keychain** (macOS Keychain, Windows Credential Manager, Linux Secret Service) — never in any file
- No telemetry — data goes only to your configured LLM provider and LinkedIn (when you approve a post with `y`)
- Drafts are stored locally at `.buildtopost/state.json` — this directory is auto-gitignored

---

## Updating

```bash
pipx upgrade buildtopost
```

Or if installed locally with `pip install -e .`, just `git pull`.

---

## Roadmap (Next Version)

Planned features for upcoming releases:

- **Localhost runner & visual capture** — automatically start local dev servers (`localhost`), capture screenshots of the running app, and attach them to your LinkedIn post
- **Demo video recording** — record short app walkthrough videos and attach them directly to LinkedIn posts
