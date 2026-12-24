"""Terminal review loop for BuildToPost.

Handles:
  - Stack confirmation prompt ([y] confirm / [e] edit / [n] skip)
  - Draft display and y/a/r/n review loop
"""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Literal, Optional, Tuple

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.rule import Rule
from rich.text import Text

console = Console()


# ---------------------------------------------------------------------------
# Stack confirmation
# ---------------------------------------------------------------------------

StackConfirmResult = Tuple[Literal["confirmed", "edited", "skipped"], str]


def stack_confirmation_prompt(detected_stack: str) -> StackConfirmResult:
    """Print detected stack and ask user to confirm, edit, or skip.

    Returns:
        A tuple of (action, stack_string) where action is one of:
          "confirmed" — user accepted the detected stack
          "edited"    — user provided a corrected stack string
          "skipped"   — user pressed n (proceed anyway with detected stack)
    """
    console.print()
    console.print(Rule("[bold cyan]Detected Stack[/bold cyan]"))
    console.print(f"  [green]{detected_stack}[/green]")
    console.print()
    console.print("  [dim]Does this look right?[/dim]")
    console.print()

    while True:
        choice = Prompt.ask(
            "  [[bold]y[/bold]] confirm  [[bold]e[/bold]] edit  [[bold]n[/bold]] skip",
            choices=["y", "e", "n"],
            default="y",
            show_choices=False,
            show_default=False,
            console=console,
        )

        if choice == "y":
            return "confirmed", detected_stack

        elif choice == "e":
            edited = Prompt.ask(
                "  Enter corrected stack",
                default=detected_stack,
                console=console,
            )
            return "edited", edited.strip() or detected_stack

        elif choice == "n":
            console.print(
                "  [dim]Skipping confirmation — proceeding with detected stack.[/dim]"
            )
            return "skipped", detected_stack


# ---------------------------------------------------------------------------
# Draft display + review loop
# ---------------------------------------------------------------------------

ReviewAction = Literal["post", "cancel"]


def review_draft_loop(
    initial_draft: str,
    generate_revision_fn,  # callable(feedback: str, previous_drafts: list[str]) -> str
) -> Tuple[ReviewAction, str]:
    """Display a draft and run the y/a/r/n review loop.

    Args:
        initial_draft: The first draft to display.
        generate_revision_fn: A callable that takes (feedback, draft_history) and
            returns a revised draft string. Called when user chooses [r].

    Returns:
        A tuple of (action, final_draft) where action is "post" or "cancel".
    """
    current_draft = initial_draft
    draft_history: list[str] = []

    while True:
        _display_draft(current_draft)

        console.print()
        choice = Prompt.ask(
            "  [[bold]y[/bold]] post  [[bold]a[/bold]] add line  [[bold]r[/bold]] rewrite  [[bold]n[/bold]] cancel",
            choices=["y", "a", "r", "n"],
            show_choices=False,
            show_default=False,
            console=console,
        )

        if choice == "y":
            return "post", current_draft

        elif choice == "a":
            current_draft = _add_line_to_draft(current_draft)

        elif choice == "n":
            console.print(
                "\n  [dim]Draft cancelled. Your scan is saved — re-run `b2p` to draft again.[/dim]\n"
            )
            return "cancel", current_draft

        elif choice == "r":
            feedback = _get_rewrite_feedback()
            if not feedback:
                console.print("  [dim]No feedback entered — showing current draft again.[/dim]")
                continue

            console.print("\n  [dim]Generating revised draft...[/dim]\n")
            draft_history.append(current_draft)
            try:
                current_draft = generate_revision_fn(feedback, list(draft_history))
            except Exception as exc:
                console.print(f"\n  [bold red][ERROR][/bold red] Failed to generate revision: {exc}")
                console.print("  [dim]Keeping current draft. Try [r] again or [n] to cancel.[/dim]")


def _display_draft(draft: str) -> None:
    """Render the draft in a Rich panel."""
    console.print()
    console.print(
        Panel(
            Text(draft, overflow="fold"),
            title="[bold cyan]Generated Draft[/bold cyan]",
            border_style="cyan",
            padding=(1, 2),
        )
    )
    word_count = len(draft.split())
    console.print(f"  [dim]{word_count} words[/dim]")


def _get_rewrite_feedback() -> str:
    """Prompt for free-text rewrite feedback."""
    console.print()
    console.print("  [dim]What would you like changed?[/dim]")
    console.print(
        "  [dim](e.g. \"less formal\", \"shorter\", \"mention the auth flow\", \"punchier hook\")[/dim]"
    )
    feedback = Prompt.ask("  Feedback", console=console)
    return feedback.strip()


def _insert_line(draft: str, new_line: str, after_line: Optional[int]) -> str:
    """Insert new_line into draft after the 1-based line number, or at the end if None."""
    lines = draft.splitlines()
    if after_line is None:
        lines.append(new_line)
    else:
        idx = max(0, min(after_line, len(lines)))
        lines.insert(idx, new_line)
    return "\n".join(lines)


def _add_line_to_draft(draft: str) -> str:
    """Prompt the user to add a single line at the bottom or after a specific line."""
    lines = draft.splitlines()
    console.print()
    for i, line in enumerate(lines, start=1):
        console.print(f"  [dim]{i:>3} |[/dim] {line}")

    console.print()
    new_line = Prompt.ask("  Line to add (Enter to cancel)", default="", show_default=False, console=console)
    if not new_line.strip():
        console.print("  [dim]No line added — keeping current draft.[/dim]")
        return draft

    while True:
        pos = Prompt.ask(
            f"  Insert after line [dim](Enter = bottom, 0 = top, 1-{len(lines)})[/dim]",
            default="",
            show_default=False,
            console=console,
        ).strip()

        if pos == "":
            return _insert_line(draft, new_line, None)

        try:
            line_num = int(pos)
            if 0 <= line_num <= len(lines):
                return _insert_line(draft, new_line, line_num)
        except ValueError:
            pass

        console.print(f"  [yellow]Please enter a number between 0 and {len(lines)}, or press Enter for bottom.[/yellow]")


# ---------------------------------------------------------------------------
# Media attachments
# ---------------------------------------------------------------------------

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".wmv"}
MAX_IMAGES = 9


def _parse_media_paths(raw: str) -> list[Path]:
    """Parse comma-separated file paths, handling drag-and-drop quotes/escapes."""
    paths: list[Path] = []
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        try:
            parts = shlex.split(token)
            resolved = " ".join(parts) if parts else token
        except ValueError:
            resolved = token.strip("'\"")
        paths.append(Path(resolved).expanduser())
    return paths


def prompt_media_attachments() -> list[Path]:
    """Prompt the user to optionally attach image(s) or a video before posting."""
    console.print()
    console.print(
        "  [dim]Attach images (.png, .jpg, .gif) or a video (.mp4, .mov)?[/dim]"
    )
    console.print(
        "  [dim]Paste/drag path(s) separated by commas, or press Enter to post text-only.[/dim]"
    )

    while True:
        raw = Prompt.ask("  Media", default="", show_default=False, console=console).strip()
        if not raw:
            return []

        paths = _parse_media_paths(raw)
        if not paths:
            return []

        valid_paths: list[Path] = []
        has_image = False
        has_video = False
        error: Optional[str] = None

        for p in paths:
            if not p.is_file():
                error = f"File not found: {p}"
                break
            ext = p.suffix.lower()
            if ext in IMAGE_EXTENSIONS:
                has_image = True
            elif ext in VIDEO_EXTENSIONS:
                has_video = True
            else:
                error = f"Unsupported file type '{ext}' ({p.name})."
                break
            valid_paths.append(p)

        if not error and has_image and has_video:
            error = "LinkedIn doesn't allow mixing images and videos in one post. Attach either image(s) or a video."
        elif not error and has_video and len(valid_paths) > 1:
            error = "Only 1 video can be attached per post."
        elif not error and has_image and len(valid_paths) > MAX_IMAGES:
            error = f"LinkedIn allows up to {MAX_IMAGES} images per post."

        if error:
            console.print(f"  [yellow]{error}[/yellow]")
            continue

        names = ", ".join(p.name for p in valid_paths)
        kind = "video" if has_video else f"{len(valid_paths)} image(s)"
        console.print(f"  [green]Attached {kind}:[/green] {names}")
        return valid_paths
