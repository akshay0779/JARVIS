"""Persistent JSON-backed short-term session and long-term preference memory."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_PERMISSIONS: dict[str, bool] = {
    "all_drives_access": True,
    "process_service_control": True,
    "ui_input_control": True,
    "shell_access": True,
    "system_hardware_control": True,
    "allow_admin_elevation": True,
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryStore:
    """Stores conversation history per session and durable user preferences."""

    def __init__(self, data_dir: Path, max_context_messages: int = 20) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_path = self.data_dir / "sessions.json"
        self.preferences_path = self.data_dir / "preferences.json"
        self.permissions_path = self.data_dir / "permissions.json"
        self.max_context_messages = max_context_messages
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = self._load_json(self.sessions_path, {})
        self._preferences: dict[str, str] = self._load_json(self.preferences_path, {})
        saved_perms = self._load_json(self.permissions_path, {})
        self._permissions: dict[str, bool] = {
            k: bool(saved_perms.get(k, default)) for k, default in DEFAULT_PERMISSIONS.items()
        }

    @staticmethod
    def _load_json(path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            with path.open("r", encoding="utf-8") as handle:
                return json.load(handle)
        except (json.JSONDecodeError, OSError):
            return default

    @staticmethod
    def _save_json(path: Path, payload: Any) -> None:
        tmp_path = path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
        tmp_path.replace(path)

    def add_message(self, session_id: str, role: str, content: str, intent: str = "chat") -> None:
        """Append a message to a session and persist it."""
        now = _utc_now_iso()
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                title = content.strip()[:48] or "New Session"
                session = {"title": title, "updated_at": now, "messages": []}
                self._sessions[session_id] = session
            elif session.get("title") in {"", "New Session"} and role == "user":
                session["title"] = content.strip()[:48] or "New Session"

            session["updated_at"] = now
            session["messages"].append(
                {
                    "role": role,
                    "content": content,
                    "timestamp": now,
                    "intent": intent,
                }
            )
            self._save_json(self.sessions_path, self._sessions)

    def get_llm_context(self, session_id: str) -> list[dict[str, str]]:
        """Return recent messages formatted for OpenAI/Groq chat completions."""
        with self._lock:
            session = self._sessions.get(session_id, {})
            messages = session.get("messages", [])[-self.max_context_messages :]
            return [{"role": m["role"], "content": m["content"]} for m in messages]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        """Return full session dict or None."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            return {
                "session_id": session_id,
                "title": session.get("title", "Session"),
                "updated_at": session.get("updated_at", ""),
                "messages": list(session.get("messages", [])),
            }

    def list_sessions(self) -> list[dict[str, Any]]:
        """List session summaries ordered by most recently updated."""
        with self._lock:
            summaries = [
                {
                    "session_id": sid,
                    "title": data.get("title", "Session"),
                    "updated_at": data.get("updated_at", ""),
                    "message_count": len(data.get("messages", [])),
                }
                for sid, data in self._sessions.items()
            ]
        summaries.sort(key=lambda item: item["updated_at"], reverse=True)
        return summaries

    def sessions_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def clear_session(self, session_id: str | None = None) -> int:
        """Clear a single session or all sessions; return count of cleared sessions."""
        with self._lock:
            if session_id:
                if session_id in self._sessions:
                    del self._sessions[session_id]
                    self._save_json(self.sessions_path, self._sessions)
                    return 1
                return 0
            count = len(self._sessions)
            self._sessions = {}
            self._save_json(self.sessions_path, self._sessions)
            return count

    def set_preference(self, key: str, value: str) -> None:
        """Store or update a long-term user preference."""
        cleaned_key = key.strip().lower()
        cleaned_value = value.strip()
        if not cleaned_key or not cleaned_value:
            return
        with self._lock:
            self._preferences[cleaned_key] = cleaned_value
            self._save_json(self.preferences_path, self._preferences)

    def get_preferences(self) -> dict[str, str]:
        with self._lock:
            return dict(self._preferences)

    def format_preferences_prompt(self) -> str:
        """Format stored preferences as a concise block for the LLM system prompt."""
        prefs = self.get_preferences()
        if not prefs:
            return ""
        lines = [f"- {key}: {val}" for key, val in prefs.items()]
        return "Known user preferences:\n" + "\n".join(lines)

    def get_permissions(self) -> dict[str, bool]:
        with self._lock:
            return dict(self._permissions)

    def set_permissions(self, updates: dict[str, bool]) -> dict[str, bool]:
        with self._lock:
            for key in DEFAULT_PERMISSIONS:
                if key in updates:
                    self._permissions[key] = bool(updates[key])
            self._save_json(self.permissions_path, self._permissions)
            return dict(self._permissions)
