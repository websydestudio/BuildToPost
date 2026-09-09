"""State persistence for BuildToPost.

State is stored per-project at <project_root>/.buildtopost/state.json.
Each stage that completes writes its output here so a crash or network
failure can resume from the last completed stage.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel

STATE_DIR_NAME = ".buildtopost"
STATE_FILE_NAME = "state.json"

# Valid stage names, in order of progression
STAGES = ("scanned", "stack_confirmed", "drafted", "posted")


class BuildToPostState(BaseModel):
    """Pydantic model for .buildtopost/state.json."""

    stage: str  # one of STAGES
    scanned_profile: str = ""
    detected_stack: str = ""
    draft_text: str = ""
    draft_history: List[str] = []
    created_at: str = ""
    updated_at: str = ""

    # Optional: store the project path for reference
    project_path: Optional[str] = None


def _state_file(project_root: Path) -> Path:
    return project_root / STATE_DIR_NAME / STATE_FILE_NAME


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def load_state(project_root: Path) -> Optional[BuildToPostState]:
    """Load existing state from disk, or return None if no state file exists."""
    state_file = _state_file(project_root)
    if not state_file.exists():
        return None
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return BuildToPostState(**data)
    except Exception:
        # Corrupted state file — treat as no state
        return None


def save_state(project_root: Path, state: BuildToPostState) -> None:
    """Persist state to disk. Creates .buildtopost/ directory if needed."""
    state_dir = project_root / STATE_DIR_NAME
    state_dir.mkdir(parents=True, exist_ok=True)

    # Add .gitignore so the state dir is never accidentally committed
    gitignore = state_dir / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text("# BuildToPost state — do not commit\n*\n", encoding="utf-8")

    state.updated_at = _now_iso()
    state_file = _state_file(project_root)
    state_file.write_text(
        json.dumps(state.model_dump(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def new_state(project_root: Path) -> BuildToPostState:
    """Create a fresh state object (before any stage has run)."""
    now = _now_iso()
    return BuildToPostState(
        stage="",
        created_at=now,
        updated_at=now,
        project_path=str(project_root),
    )
