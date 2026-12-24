"""BuildToPost CLI -- Typer entry point.

Commands:
  b2p          -- main flow: scan -> confirm -> draft -> review -> post
  b2p auth     -- LinkedIn OAuth setup
  b2p config   -- configure LLM endpoint, API key and model names
  b2p status   -- check LinkedIn token validity
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.rule import Rule

from .config import PROVIDER_PRESETS, load_config, _write_config
from .linkedin import auth_flow, check_token_status, post_to_linkedin
from .llm import generate_draft, summarize_stack
from .review import prompt_media_attachments, review_draft_loop, stack_confirmation_prompt
from .scanner import scan_project
from .state import STAGES, BuildToPostState, load_state, new_state, save_state

app = typer.Typer(
    name="b2p",
    help="Turn a finished project into a LinkedIn post in one command.",
    add_completion=False,
    invoke_without_command=True,
)

console = Console()
err_console = Console(stderr=True)


def _error(msg: str) -> None:
    err_console.print(f"\n[bold red][ERROR][/bold red] {msg}\n")


def _success(msg: str) -> None:
    console.print(f"\n[bold green]✓[/bold green] {msg}\n")


# ---------------------------------------------------------------------------
# Main command
# ---------------------------------------------------------------------------

@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    path: Optional[str] = typer.Option(
        None, "--path", "-p", help="Path to the project directory (defaults to current directory)."
    ),
    force_rescan: bool = typer.Option(
        False, "--rescan", "-r", help="Ignore saved state and start fresh scan."
    ),
) -> None:
    """Scan a project and generate a LinkedIn post draft."""
    # If a subcommand (auth/config/status) was invoked, let it handle everything
    if ctx.invoked_subcommand is not None:
        return

    project_root = Path(path).resolve() if path else Path.cwd()

    if not project_root.is_dir():
        _error(f"'{project_root}' is not a valid directory.")
        raise typer.Exit(1)

    config = load_config()

    console.print()
    console.print(Rule("[bold cyan]BuildToPost[/bold cyan]"))
    console.print(f"  Project: [bold]{project_root}[/bold]")
    console.print()

    # --- Resume from saved state? ---
    state = load_state(project_root) if not force_rescan else None

    if state and state.stage in STAGES:
        stage_idx = STAGES.index(state.stage)
        console.print(
            f"  [dim]Resuming from saved state (stage: [bold]{state.stage}[/bold]).[/dim]"
        )
        if state.stage == "posted":
            console.print("  [green]This project's post has already been published.[/green]")
            console.print(
                "  [dim]Run with [bold]--rescan[/bold] to create a new post.[/dim]"
            )
            raise typer.Exit(0)
    else:
        state = new_state(project_root)
        stage_idx = -1

    # === Stage 1: Scan ===
    if stage_idx < STAGES.index("scanned"):
        console.print(Rule("[dim]Scanning project...[/dim]"))
        try:
            scanned_profile, detected_stack = scan_project(
                str(project_root),
                excluded_dirs=config.excluded_dirs,
                max_files=config.max_files_scanned,
                max_file_bytes=config.max_file_size_bytes,
            )
        except Exception as e:
            _error(f"Scan failed: {e}")
            raise typer.Exit(1)

        if not scanned_profile.strip():
            _error(
                "Nothing scannable found in this directory. "
                "Make sure you're running b2p from a project's root folder."
            )
            raise typer.Exit(1)

        state.scanned_profile = scanned_profile
        state.detected_stack = detected_stack
        state.stage = "scanned"
        save_state(project_root, state)
        console.print("  [dim]Scan complete.[/dim]")
    else:
        console.print("  [dim]Using saved scan.[/dim]")

    # === Stage 2: Stack confirmation ===
    if stage_idx < STAGES.index("stack_confirmed"):
        console.print(Rule("[dim]Confirming stack...[/dim]"))
        refined_stack = summarize_stack(
            state.scanned_profile, state.detected_stack, config
        )
        action, confirmed_stack = stack_confirmation_prompt(refined_stack)
        state.detected_stack = confirmed_stack
        state.stage = "stack_confirmed"
        save_state(project_root, state)

    # === Stage 3: Draft generation ===
    if stage_idx < STAGES.index("drafted"):
        console.print()
        console.print(Rule("[dim]Generating draft...[/dim]"))
        try:
            draft = generate_draft(
                profile=state.scanned_profile,
                config=config,
                feedback=None,
                previous_drafts=None,
                detected_stack=state.detected_stack,
            )
        except Exception as e:
            _error(str(e))
            console.print(
                "  [dim]Your scan has been saved. Fix the issue above and re-run to resume.[/dim]"
            )
            raise typer.Exit(1)

        state.draft_text = draft
        state.draft_history = []
        state.stage = "drafted"
        save_state(project_root, state)

    # === Stage 4: Review loop ===
    def _revision_fn(feedback: str, draft_history: list[str]) -> str:
        revised = generate_draft(
            profile=state.scanned_profile,
            config=config,
            feedback=feedback,
            previous_drafts=draft_history,
            detected_stack=state.detected_stack,
        )
        state.draft_history = draft_history + [state.draft_text]
        state.draft_text = revised
        save_state(project_root, state)
        return revised

    action, final_draft = review_draft_loop(
        initial_draft=state.draft_text,
        generate_revision_fn=_revision_fn,
    )

    if action == "cancel":
        raise typer.Exit(0)

    media_paths = prompt_media_attachments()

    # === Stage 5: Post to LinkedIn ===
    console.print(Rule("[dim]Posting to LinkedIn...[/dim]"))
    success, message = post_to_linkedin(final_draft, media_paths=media_paths)

    if success:
        state.stage = "posted"
        save_state(project_root, state)
        _success(message)
    else:
        _error(message)
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# `buildtopost auth` -- LinkedIn OAuth setup
# ---------------------------------------------------------------------------

@app.command("auth")
def auth_command() -> None:
    """Set up LinkedIn authentication (one-time OAuth flow)."""
    console.print()
    console.print(Rule("[bold cyan]LinkedIn Authentication[/bold cyan]"))
    console.print("""
  To authenticate with LinkedIn, you need a LinkedIn Developer App.
  If you haven't created one yet:

  1. Go to https://www.linkedin.com/developers/apps
  2. Create a new app (name: anything, company: your profile)
  3. Under "Products", request access to "Share on LinkedIn"
  4. Under "Auth" tab, add this Redirect URL:
     [bold]http://localhost:8765/callback[/bold]
  5. Copy your Client ID and Client Secret from the "Auth" tab.
""")

    client_id = typer.prompt("  LinkedIn Client ID")
    client_secret = typer.prompt("  LinkedIn Client Secret", hide_input=True)

    if not client_id or not client_secret:
        _error("Client ID and Client Secret are required.")
        raise typer.Exit(1)

    success = auth_flow(client_id.strip(), client_secret.strip())
    if not success:
        _error("Authentication failed. See above for details.")
        raise typer.Exit(1)

    _success("You're authenticated! Run `b2p` in any project directory to get started.")


# ---------------------------------------------------------------------------
# `buildtopost config` -- interactive configuration
# ---------------------------------------------------------------------------

@app.command("config")
def config_command() -> None:
    """Configure LLM provider, API key, and model names."""
    config = load_config()

    console.print()
    console.print(Rule("[bold cyan]BuildToPost Configuration[/bold cyan]"))
    console.print("  [dim]Choose an OpenAI-compatible LLM provider:[/dim]\n")

    for key, preset in PROVIDER_PRESETS.items():
        hint = f"  ({preset['key_url']})" if preset["key_url"] else ""
        console.print(f"    [bold]{key}[/bold]. {preset['name']}[dim]{hint}[/dim]")
    console.print()

    choice = typer.prompt("  Provider choice", default="1").strip()
    preset = PROVIDER_PRESETS.get(choice)

    if preset and preset["base_url"]:
        default_url = preset["base_url"]
        default_draft = preset["draft_model"]
        default_confirm = preset["confirm_model"]
        needs_key = preset["needs_key"]
        console.print(f"\n  [dim]Selected: [bold]{preset['name']}[/bold][/dim]")
    else:
        default_url = config.api_base_url
        default_draft = config.draft_model
        default_confirm = config.confirm_model
        needs_key = True

    console.print("  [dim]Press Enter to accept the default shown in brackets.[/dim]\n")

    api_url = typer.prompt("  API base URL", default=default_url)
    if needs_key:
        api_key = typer.prompt(
            "  API key (leave blank to keep current key)",
            default=config.api_key or "",
            hide_input=True,
        )
    else:
        api_key = ""

    draft_model = typer.prompt(
        "  Draft model (used for post generation)",
        default=default_draft,
    )
    confirm_model = typer.prompt(
        "  Confirm model (used for stack confirmation, can be smaller/same)",
        default=default_confirm,
    )

    config.api_base_url = api_url.strip().rstrip("/")
    config.api_key = api_key.strip()
    config.draft_model = draft_model.strip()
    config.confirm_model = confirm_model.strip()

    _write_config(config)
    _success("Configuration saved to ~/.buildtopost/config.toml")

    masked = (
        config.api_key[:8] + "..." + config.api_key[-4:]
        if len(config.api_key) > 12
        else ("set" if config.api_key else "not set")
    )
    console.print("  Current settings:")
    console.print(f"    API URL       : [green]{config.api_base_url}[/green]")
    console.print(f"    API key       : [green]{masked}[/green]")
    console.print(f"    Draft model   : [green]{config.draft_model}[/green]")
    console.print(f"    Confirm model : [green]{config.confirm_model}[/green]")
    console.print()


# ---------------------------------------------------------------------------
# `buildtopost status` -- token validity check
# ---------------------------------------------------------------------------

@app.command("status")
def status_command() -> None:
    """Check the validity of your stored LinkedIn token."""
    console.print()
    console.print(Rule("[bold cyan]BuildToPost Status[/bold cyan]"))

    is_valid, message = check_token_status()

    if is_valid:
        console.print(f"\n  [green]LinkedIn:[/green] {message}")
    else:
        console.print(f"\n  [red]LinkedIn:[/red] {message}")

    config = load_config()
    masked = (
        config.api_key[:8] + "..." + config.api_key[-4:]
        if len(config.api_key) > 12
        else ("set" if config.api_key else "not set")
    )
    console.print(f"\n  [dim]API URL    : {config.api_base_url}[/dim]")
    console.print(f"  [dim]API key    : {masked}[/dim]")
    console.print(f"  [dim]Draft model: {config.draft_model}[/dim]")
    console.print()


# ---------------------------------------------------------------------------
# Entry point guard (for `python -m buildtopost`)
# ---------------------------------------------------------------------------

def run() -> None:
    app()


if __name__ == "__main__":
    run()
