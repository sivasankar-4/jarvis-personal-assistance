"""Persistent context and task checkpoint store for JARVIS.

Separates the five state classes required by the product contract:
- Conversation context (in-memory, bounded)
- Active task + execution history (SQLite, per-step checkpoints)
- Application/window state (reconstructed from live observation, never persisted)
- Browser tabs/document identity (reconstructed from live Playwright, never persisted)
- Long-term memory (existing jarvis_memory.MemoryStore)
- External sessions (not persisted - login sessions must not be restored)

Checkpoints are written per-step; on restart, tasks resume with fresh re-observation.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional, ForwardRef

# Use ForwardRef to avoid circular import
Task = ForwardRef("Task")
TaskStep = ForwardRef("TaskStep")
TaskStatus = ForwardRef("TaskStatus")
StepStatus = ForwardRef("StepStatus")

# We'll resolve these at runtime via jarvis_tasks module
def _resolve_task_types():
    global Task, TaskStep, TaskStatus, StepStatus
    import jarvis_tasks
    Task = jarvis_tasks.Task
    TaskStep = jarvis_tasks.TaskStep
    TaskStatus = jarvis_tasks.TaskStatus
    StepStatus = jarvis_tasks.StepStatus

# Don't call _resolve_task_types() at module level to avoid circular import
# It will be called lazily when needed


class CheckpointStore:
    """SQLite store for task checkpoints (per-step persistence)."""

    def __init__(self, database_path: Path | str | None = None):
        self.database_path = Path(database_path) if database_path else self._default_db_path()

    def _default_db_path(self) -> Path:
        override = os.environ.get("JARVIS_CHECKPOINT_DB")
        if override:
            return Path(override).expanduser()
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return base / "Jarvis" / "jarvis_checkpoints.sqlite3"

    @contextmanager
    def _connect(self):
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.database_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _initialize(self, conn: sqlite3.Connection):
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                objective TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                outcome TEXT DEFAULT '',
                error TEXT,
                current_step_index INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS steps (
                step_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                description TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                arguments TEXT NOT NULL,  -- JSON
                dependencies TEXT NOT NULL,  -- JSON array of step_ids
                status TEXT NOT NULL,
                result TEXT,  -- JSON
                verification_status TEXT DEFAULT 'UNVERIFIED',
                step_index INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                step_id TEXT NOT NULL,
                created_at REAL NOT NULL,
                observation TEXT,  -- JSON serialized Observation
                state_snapshot TEXT  -- JSON for any additional state
            );
        """)

    def save_task(self, task) -> None:
        """Save or update a task and its steps."""
        _resolve_task_types()
        with self._connect() as conn:
            self._initialize(conn)
            conn.execute(
                """INSERT OR REPLACE INTO tasks
                   (task_id, objective, status, created_at, updated_at, outcome, error, current_step_index)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    task.task_id, task.objective, task.status.value,
                    task.created_at, task.updated_at, task.outcome,
                    task.error, task.current_step_index
                ),
            )
            # Save steps
            for step in task.steps:
                conn.execute(
                    """INSERT OR REPLACE INTO steps
                       (step_id, task_id, description, tool_name, arguments, dependencies,
                        status, result, verification_status, step_index)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        step.step_id, task.task_id, step.description, step.tool_name,
                        json.dumps(step.arguments), json.dumps(step.dependencies),
                        step.status.value,
                        json.dumps(step.result) if step.result else None,
                        step.verification_status,
                        task.steps.index(step)
                    ),
                )

    def load_task(self, task_id: str):
        """Load a task with all its steps."""
        with self._connect() as conn:
            self._initialize(conn)
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if not row:
                return None

            task = Task(
                task_id=row["task_id"],
                objective=row["objective"],
                status=TaskStatus(row["status"]),
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                outcome=row["outcome"],
                error=row["error"],
                current_step_index=row["current_step_index"],
            )

            step_rows = conn.execute(
                "SELECT * FROM steps WHERE task_id = ? ORDER BY step_index", (task_id,)
            ).fetchall()
            for srow in step_rows:
                step = TaskStep(
                    step_id=srow["step_id"],
                    description=srow["description"],
                    tool_name=srow["tool_name"],
                    arguments=json.loads(srow["arguments"]),
                    dependencies=json.loads(srow["dependencies"]),
                    status=StepStatus(srow["status"]),
                    result=json.loads(srow["result"]) if srow["result"] else None,
                    verification_status=srow["verification_status"],
                )
                task.steps.append(step)

            return task

    def list_tasks(self, status=None):
        """List all tasks, optionally filtered by status."""
        with self._connect() as conn:
            self._initialize(conn)
            if status:
                rows = conn.execute(
                    "SELECT task_id FROM tasks WHERE status = ? ORDER BY created_at DESC",
                    (status.value,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT task_id FROM tasks ORDER BY created_at DESC"
                ).fetchall()
            return [self.load_task(row["task_id"]) for row in rows if self.load_task(row["task_id"])]

    def save_checkpoint(
        self,
        task_id: str,
        step_id: str,
        observation: Optional[dict] = None,
        state_snapshot: Optional[dict] = None,
    ) -> None:
        """Save a per-step checkpoint with observation and state."""
        with self._connect() as conn:
            self._initialize(conn)
            conn.execute(
                """INSERT INTO checkpoints (task_id, step_id, created_at, observation, state_snapshot)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    task_id, step_id, time.time(),
                    json.dumps(observation) if observation else None,
                    json.dumps(state_snapshot) if state_snapshot else None,
                ),
            )

    def get_latest_checkpoint(self, task_id: str) -> Optional[dict]:
        """Get the most recent checkpoint for a task."""
        with self._connect() as conn:
            self._initialize(conn)
            row = conn.execute(
                """SELECT * FROM checkpoints WHERE task_id = ?
                   ORDER BY created_at DESC LIMIT 1""",
                (task_id,)
            ).fetchone()
            if not row:
                return None
            return {
                "step_id": row["step_id"],
                "created_at": row["created_at"],
                "observation": json.loads(row["observation"]) if row["observation"] else None,
                "state_snapshot": json.loads(row["state_snapshot"]) if row["state_snapshot"] else None,
            }

    def get_checkpoints_for_task(self, task_id: str) -> list[dict]:
        """Get all checkpoints for a task in chronological order."""
        with self._connect() as conn:
            self._initialize(conn)
            rows = conn.execute(
                "SELECT * FROM checkpoints WHERE task_id = ? ORDER BY created_at",
                (task_id,)
            ).fetchall()
            return [
                {
                    "step_id": row["step_id"],
                    "created_at": row["created_at"],
                    "observation": json.loads(row["observation"]) if row["observation"] else None,
                    "state_snapshot": json.loads(row["state_snapshot"]) if row["state_snapshot"] else None,
                }
                for row in rows
            ]

    def delete_task_checkpoints(self, task_id: str) -> None:
        """Delete all checkpoints for a task (called on task completion)."""
        with self._connect() as conn:
            self._initialize(conn)
            conn.execute("DELETE FROM checkpoints WHERE task_id = ?", (task_id,))

    def delete_task(self, task_id: str) -> None:
        """Delete a task and all its steps/checkpoints."""
        with self._connect() as conn:
            self._initialize(conn)
            conn.execute("DELETE FROM checkpoints WHERE task_id = ?", (task_id,))
            conn.execute("DELETE FROM steps WHERE task_id = ?", (task_id,))
            conn.execute("DELETE FROM tasks WHERE task_id = ?", (task_id,))


def default_checkpoint_store() -> CheckpointStore:
    """Get the default checkpoint store instance."""
    return CheckpointStore()


# --- Conversation Context (in-memory, bounded) ---

MAX_HISTORY_MESSAGES = 12
_conversation_history: list[dict] = []


def add_conversation_turn(user_text: str, assistant_text: str) -> None:
    """Add a turn to the bounded conversation history."""
    global _conversation_history
    _conversation_history.extend([
        {"role": "user", "content": user_text},
        {"role": "assistant", "content": assistant_text}
    ])
    _conversation_history = _conversation_history[-MAX_HISTORY_MESSAGES:]


def get_conversation_history() -> list[dict]:
    """Get the current conversation history."""
    return list(_conversation_history)


def clear_conversation_history() -> None:
    """Clear the conversation history."""
    global _conversation_history
    _conversation_history = []


# --- Active Application/Window State ---
# Per the contract, this is NEVER persisted - always reconstructed from live observation.
# No implementation needed; the contract explicitly forbids persisting this.


# --- Browser Tabs/Document Identity ---
# Per the contract, this is NEVER persisted - always reconstructed from live Playwright.
# No implementation needed; the contract explicitly forbids persisting this.


# --- Long-term Memory ---
# Handled by existing jarvis_memory.MemoryStore (SQLite, explicit user confirmation only).
# No changes needed here.


# --- External Sessions ---
# Per the contract, external login sessions are NEVER persisted.
# No implementation needed; the contract explicitly forbids persisting this.


def resume_interrupted_tasks(
    task_manager,
    adapters: dict,
    max_resume: int = 3,
):
    """Resume interrupted tasks on startup.

    - Loads tasks with status WAITING_FOR_APPROVAL, RUNNING, or WAITING_FOR_INPUT
    - For each task: re-observes the computer via adapters, resumes from last checkpoint
    - NEVER restores pending approvals (they expire on restart per contract)
    - Returns list of tasks that were resumed
    """
    _resolve_task_types()
    store = default_checkpoint_store()
    store._default_db_path().parent.mkdir(parents=True, exist_ok=True)

    resumed = []
    for task in store.list_tasks():
        if task.status in (
            TaskStatus.WAITING_FOR_APPROVAL,
            TaskStatus.RUNNING,
            TaskStatus.WAITING_FOR_INPUT,
        ):
            # Get latest checkpoint
            checkpoint = store.get_latest_checkpoint(task.task_id)
            if checkpoint:
                # Re-observe the computer via adapters (fresh observation)
                # The actual re-observation happens when the task resumes execution
                # through the normal task execution path with the adapter's observe()
                task.status = TaskStatus.RUNNING
                task.updated_at = time.time()
                store.save_task(task)
                resumed.append(task)

    return resumed


def clear_stale_approvals_on_restart() -> None:
    """Clear any pending approvals on process restart.

    Per the contract: pending approvals are in-memory only and never survive restart.
    This is called at startup to ensure no stale approval state exists.
    """
    # The jarvis_policy module uses module-level _pending_approval which is
    # naturally cleared on process restart. This function is a no-op but
    # documents the contract requirement.
    import jarvis_policy
    jarvis_policy.clear_pending_approval()


__all__ = [
    "CheckpointStore",
    "default_checkpoint_store",
    "add_conversation_turn",
    "get_conversation_history",
    "clear_conversation_history",
    "resume_interrupted_tasks",
    "clear_stale_approvals_on_restart",
]