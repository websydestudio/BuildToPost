"""Terminal review loop for BuildToPost.

Handles:
  - Stack confirmation prompt ([y] confirm / [e] edit / [n] skip)
  - Draft display and y/r/n review loop
"""

from __future__ import annotations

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
    """Display a draft and run the y/r/n review loop.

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
            "  [[bold]y[/bold]] post  [[bold]r[/bold]] rewrite  [[bold]n[/bold]] cancel",
            choices=["y", "r", "n"],
            show_choices=False,
            show_default=False,
            console=console,
        )

        if choice == "y":
            return "post", current_draft

        elif choice == "n":
            console.print(
                "\n  [dim]Draft cancelled. Your scan is saved — re-run `buildtopost` to draft again.[/dim]\n"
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
