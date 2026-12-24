"""OpenAI-compatible LLM client for BuildToPost.

Handles:
  - Draft generation (full post draft)
  - Stack confirmation summary (cheap, fast model)
  - Map-reduce fallback when profile exceeds token budget
  - 30s timeout + clear error messages
"""

from __future__ import annotations

from typing import List, Optional

import httpx

from .config import BuildToPostConfig
from .tokens import count_tokens

# Token budget for a single call — if profile exceeds this, use map-reduce
_TOKEN_BUDGET = 60_000

# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

_DRAFT_SYSTEM_PROMPT = """\
You are an expert LinkedIn ghostwriter for software engineers and indie builders.
Your job is to write a single, publish-ready LinkedIn post about a software project.

Guidelines:
- Tone should match the project's character — infer it from the content (technical depth, 
  audience, domain). Don't default to generic startup hype.
- Open with a hook that is specific, not clichéd. No "Excited to share..." openers.
- Mention what was built, why it matters, and what technical choices were interesting.
- Keep it between 150-300 words — punchy, not exhaustive.
- Use line breaks for readability (LinkedIn renders them). Minimal hashtags (2-3 max, 
  specific not generic). No bullet-point walls.
- Write in first person. Do not invent details not grounded in the project context.
- Do NOT add placeholder text like [INSERT X HERE]. Write the complete post.
- If "Project Links" (a public GitHub repository URL and/or a production/live URL) are provided in the context, include them naturally at the end of the post. Never invent or guess URLs that are not in the context.
- Output ONLY the post text — no preamble, no "Here is your post:", no markdown headers.
"""

_REWRITE_SYSTEM_PROMPT = """\
You are an expert LinkedIn ghostwriter. You previously wrote a LinkedIn post draft 
for a software project and the author has requested revisions.

Revise the draft based on the feedback provided. Keep what's working, change only 
what the feedback addresses, and preserve any provided public GitHub or production URLs unless asked to remove them. Output ONLY the revised post text — no preamble.
"""

_STACK_SYSTEM_PROMPT = """\
You are a tech stack detector. Given project context, produce a single concise line 
summarizing the tech stack (language, frameworks, databases, key tools).
Example output: "Python, FastAPI, PostgreSQL, Docker"
Output only the stack summary line — nothing else.
"""

_SUMMARY_SYSTEM_PROMPT = """\
You are a technical summarizer. Given the content of a single project file, 
produce a concise 3-5 sentence summary of what this file does and what 
technologies/patterns it uses. Output only the summary — no preamble.
"""


# ---------------------------------------------------------------------------
# Low-level HTTP client
# ---------------------------------------------------------------------------

def _chat(
    base_url: str,
    model: str,
    messages: List[dict],
    timeout: float = 30.0,
    api_key: str = "",
) -> str:
    """Make a single chat completion call. Returns the assistant message content.

    Raises:
        httpx.ConnectError: if the endpoint is not reachable
        httpx.TimeoutException: if the call exceeds the timeout
        ValueError: if the response structure is unexpected
    """
    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
    except httpx.ConnectError:
        raise httpx.ConnectError(
            f"Could not reach LLM endpoint at {base_url}. "
            "Check your API URL in `buildtopost config`."
        )
    except httpx.TimeoutException:
        raise httpx.TimeoutException(
            f"LLM call timed out after {timeout:.0f}s. "
            "Check that the endpoint is reachable."
        )

    data = resp.json()
    try:
        return data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(
            f"Unexpected response from LLM endpoint: {data}"
        ) from exc


# ---------------------------------------------------------------------------
# Map-reduce summarization
# ---------------------------------------------------------------------------

def _summarize_section(base_url: str, model: str, section_text: str, api_key: str = "") -> str:
    """Summarize a single section of the scanned profile."""
    messages = [
        {"role": "system", "content": _SUMMARY_SYSTEM_PROMPT},
        {"role": "user", "content": section_text[:8000]},  # hard truncate per section
    ]
    return _chat(base_url, model, messages, api_key=api_key)


def _map_reduce_profile(base_url: str, model: str, profile: str, api_key: str = "") -> str:
    """Split profile into sections and summarize each, then recombine."""
    # Split on section headers (===...===)
    import re
    sections = re.split(r"(=== .+? ===)", profile)

    summaries: List[str] = []
    i = 0
    while i < len(sections):
        chunk = sections[i].strip()
        if not chunk:
            i += 1
            continue
        if chunk.startswith("===") and i + 1 < len(sections):
            header = chunk
            body = sections[i + 1].strip() if i + 1 < len(sections) else ""
            i += 2
            combined = f"{header}\n{body}"
        else:
            combined = chunk
            i += 1

        if combined:
            summary = _summarize_section(base_url, model, combined, api_key=api_key)
            summaries.append(summary)

    return "\n\n".join(summaries)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_draft(
    profile: str,
    config: BuildToPostConfig,
    feedback: Optional[str] = None,
    previous_drafts: Optional[List[str]] = None,
    detected_stack: Optional[str] = None,
) -> str:
    """Generate (or revise) a LinkedIn post draft.

    Args:
        profile: Scanned project profile text.
        config: BuildToPost config (for model names and base URL).
        feedback: User feedback for a rewrite, or None for the initial draft.
        previous_drafts: All previous draft versions (for rewrite context).
        detected_stack: User-confirmed or edited tech stack summary.

    Returns:
        The generated draft text.
    """
    token_count = count_tokens(profile)

    # Apply map-reduce if profile is too large
    if token_count > _TOKEN_BUDGET:
        from rich.console import Console
        Console(stderr=True).print(
            f"[yellow]Profile is {token_count:,} tokens — applying map-reduce summarization...[/yellow]"
        )
        profile = _map_reduce_profile(config.api_base_url, config.draft_model, profile, api_key=config.api_key)

    stack_section = f"\n\nConfirmed tech stack: {detected_stack}" if detected_stack else ""

    if feedback is None:
        # Initial draft
        messages = [
            {"role": "system", "content": _DRAFT_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Here is the project context:\n\n{profile}{stack_section}\n\n"
                           "Write a LinkedIn post about this project.",
            },
        ]
    else:
        # Rewrite with feedback
        history_context = ""
        if previous_drafts:
            history_context = "\n\n---\nPrevious draft versions (oldest first):\n"
            for i, d in enumerate(previous_drafts, 1):
                history_context += f"\n[Version {i}]\n{d}\n"

        messages = [
            {"role": "system", "content": _REWRITE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Project context:\n\n{profile}{stack_section}"
                    f"{history_context}\n\n"
                    f"Author feedback: {feedback}\n\n"
                    "Please revise the draft based on this feedback."
                ),
            },
        ]

    return _chat(config.api_base_url, config.draft_model, messages, api_key=config.api_key)


def summarize_stack(
    profile: str,
    detected_stack: str,
    config: BuildToPostConfig,
) -> str:
    """Use the confirm_model to produce a clean one-line stack summary.

    Falls back to the locally-derived detected_stack if the LLM call fails.
    """
    try:
        messages = [
            {"role": "system", "content": _STACK_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Detected stack (from file analysis): {detected_stack}\n\n"
                    f"Project context snippet:\n\n{profile[:3000]}"
                ),
            },
        ]
        return _chat(config.api_base_url, config.confirm_model, messages, timeout=15.0, api_key=config.api_key)
    except Exception:
        # Non-critical — fall back to local detection
        return detected_stack
