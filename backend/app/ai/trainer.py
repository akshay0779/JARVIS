"""Adaptive JARVIS TrainingStore: custom triggers, correction learning, laptop indexing, and JSONL export."""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_inline_teach_command(message: str) -> tuple[str, str] | None:
    """Detect inline teaching phrases such as 'When I say study mode, open VS Code' or 'train: X -> Y'."""
    text = message.strip()
    patterns = (
        r"^(?:train|teach(?:\s+jarvis)?|learn)\s*:\s*(.+?)\s*(?:->|=>|=)\s*(.+)$",
        r"^(?:when\s+i\s+say|whenever\s+i\s+say|if\s+i\s+say)\s+['\"]?(.+?)['\"]?\s*(?:,|then|->|=>|\bdo\b)\s*(.+)$",
    )
    for pat in patterns:
        match = re.match(pat, text, flags=re.IGNORECASE)
        if match:
            phrase = match.group(1).strip().strip("'\"").rstrip(".,")
            target = match.group(2).strip().rstrip(".")
            if phrase and target and len(phrase) <= 120:
                return phrase, target
    return None


class TrainingStore:
    """Persists learned command shortcuts, correction feedback, and scanned laptop context."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "training.json"
        self._lock = threading.Lock()
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        default = {"rules": [], "examples": [], "pc_profile": {}}
        if not self.path.exists():
            return default
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            return {
                "rules": list(loaded.get("rules") or []),
                "examples": list(loaded.get("examples") or []),
                "pc_profile": dict(loaded.get("pc_profile") or {}),
            }
        except (OSError, json.JSONDecodeError):
            return default

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    @staticmethod
    def _norm(text: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[.!?]+$", "", text.strip().lower())).strip()

    def add_rule(self, phrase: str, action_prompt: str = "", reply: str = "") -> dict[str, Any]:
        clean_phrase = self._norm(phrase)
        with self._lock:
            existing = next((r for r in self._data["rules"] if r.get("norm_phrase") == clean_phrase), None)
            if existing is not None:
                existing["phrase"] = phrase.strip()
                existing["action_prompt"] = action_prompt.strip()
                existing["reply"] = reply.strip()
                existing["updated_at"] = _utc_now()
                self._save()
                return dict(existing)

            entry = {
                "id": uuid.uuid4().hex[:8],
                "phrase": phrase.strip(),
                "norm_phrase": clean_phrase,
                "action_prompt": action_prompt.strip(),
                "reply": reply.strip(),
                "hits": 0,
                "created_at": _utc_now(),
            }
            self._data["rules"].insert(0, entry)
            self._save()
            return dict(entry)

    def delete_rule(self, rule_id: str) -> bool:
        with self._lock:
            before = len(self._data["rules"])
            self._data["rules"] = [r for r in self._data["rules"] if r.get("id") != rule_id]
            changed = len(self._data["rules"]) < before
            if changed:
                self._save()
            return changed

    def match_rule(self, message: str) -> dict[str, Any] | None:
        norm_msg = self._norm(message)
        if not norm_msg:
            return None
        with self._lock:
            for rule in self._data["rules"]:
                if rule.get("norm_phrase") == norm_msg:
                    rule["hits"] = int(rule.get("hits", 0)) + 1
                    self._save()
                    return dict(rule)
        return None

    def add_feedback(
        self,
        user_prompt: str,
        assistant_reply: str,
        rating: str = "good",
        correction: str = "",
    ) -> dict[str, Any]:
        item = {
            "id": uuid.uuid4().hex[:8],
            "user_prompt": user_prompt.strip()[:600],
            "assistant_reply": (correction.strip() or assistant_reply.strip())[:1000],
            "rating": "corrected" if correction.strip() or rating == "bad" else "good",
            "created_at": _utc_now(),
        }
        with self._lock:
            self._data["examples"].insert(0, item)
            self._data["examples"] = self._data["examples"][:60]
            self._save()
            return dict(item)

    def delete_example(self, example_id: str) -> bool:
        with self._lock:
            before = len(self._data["examples"])
            self._data["examples"] = [e for e in self._data["examples"] if e.get("id") != example_id]
            changed = len(self._data["examples"]) < before
            if changed:
                self._save()
            return changed

    def scan_laptop_profile(self, system_tools: Any) -> dict[str, Any]:
        """Index installed apps, contacts, user folders, and hardware details into JARVIS's local profile."""
        apps: list[str] = []
        try:
            catalog = system_tools.app_launcher.get_catalog()
            apps = sorted({e.name for e in catalog})[:40]
        except Exception:  # noqa: BLE001
            apps = []

        contacts: list[str] = []
        try:
            if system_tools.messaging is not None:
                contacts = [str(c.get("name", "")).strip() for c in system_tools.messaging.contacts.list_contacts()[:25] if c.get("name")]
        except Exception:  # noqa: BLE001
            contacts = []

        telemetry = {}
        try:
            telemetry = system_tools.get_full_telemetry()
        except Exception:  # noqa: BLE001
            telemetry = {}

        desktop_items: list[str] = []
        desktop_dir = Path.home() / "Desktop"
        if desktop_dir.exists():
            try:
                desktop_items = [p.name for p in sorted(desktop_dir.iterdir(), key=lambda x: x.name.lower())[:20]]
            except OSError:
                desktop_items = []

        profile = {
            "scanned_at": _utc_now(),
            "user_home": str(Path.home()),
            "username": os.getenv("USERNAME", Path.home().name),
            "installed_app_count": len(apps),
            "sample_apps": apps[:25],
            "contacts": contacts,
            "drives": telemetry.get("drives") or [],
            "wifi_ssid": telemetry.get("wifi_ssid") or "",
            "desktop_items": desktop_items,
        }
        with self._lock:
            self._data["pc_profile"] = profile
            self._save()
        return profile

    def get_summary(self) -> dict[str, Any]:
        with self._lock:
            rules = list(self._data["rules"])
            examples = list(self._data["examples"])
            good_count = sum(1 for e in examples if e.get("rating") == "good")
            corrected_count = sum(1 for e in examples if e.get("rating") == "corrected")
            return {
                "rules": rules,
                "examples": examples,
                "pc_profile": dict(self._data.get("pc_profile") or {}),
                "stats": {
                    "rules_count": len(rules),
                    "examples_count": len(examples),
                    "good_count": good_count,
                    "corrected_count": corrected_count,
                },
            }

    def format_training_prompt(self) -> str:
        """Build a compact prompt block of learned corrections, aliases, and laptop context."""
        with self._lock:
            parts: list[str] = []
            profile = self._data.get("pc_profile") or {}
            if profile:
                apps = ", ".join(profile.get("sample_apps", [])[:12])
                contacts = ", ".join(profile.get("contacts", [])[:10])
                drives = ", ".join(d.get("DeviceID", "") for d in profile.get("drives", []) if d.get("DeviceID"))
                if apps:
                    parts.append(f"Learned PC apps: {apps}")
                if contacts:
                    parts.append(f"Saved contacts: {contacts}")
                if drives:
                    parts.append(f"PC drives: {drives}")

            corrections = [e for e in self._data["examples"] if e.get("rating") == "corrected"][:4]
            if corrections:
                lines = [
                    f"- When asked '{c['user_prompt']}', preferred response/behavior: {c['assistant_reply']}"
                    for c in corrections
                ]
                parts.append("Learned user corrections:\n" + "\n".join(lines))

            rules = self._data["rules"][:6]
            if rules:
                r_lines = [
                    f"- '{r['phrase']}' -> {r['action_prompt'] or r['reply']}"
                    for r in rules
                ]
                parts.append("Custom user shortcuts:\n" + "\n".join(r_lines))

            return "\n".join(parts)

    def export_jsonl(self, memory_store: Any | None = None) -> str:
        """Export training rules, feedback examples, and successful session turns as ChatML JSONL."""
        sys_msg = "You are JARVIS, an authorized personal AI operating assistant for Windows."
        rows: list[str] = []
        with self._lock:
            for r in self._data["rules"]:
                user_t = r.get("phrase", "")
                asst_t = r.get("reply") or f"Executing trained shortcut: {r.get('action_prompt', '')}"
                if user_t and asst_t:
                    rows.append(
                        json.dumps(
                            {
                                "messages": [
                                    {"role": "system", "content": sys_msg},
                                    {"role": "user", "content": user_t},
                                    {"role": "assistant", "content": asst_t},
                                ]
                            },
                            ensure_ascii=False,
                        )
                    )
            for ex in self._data["examples"]:
                u = ex.get("user_prompt", "")
                a = ex.get("assistant_reply", "")
                if u and a:
                    rows.append(
                        json.dumps(
                            {
                                "messages": [
                                    {"role": "system", "content": sys_msg},
                                    {"role": "user", "content": u},
                                    {"role": "assistant", "content": a},
                                ]
                            },
                            ensure_ascii=False,
                        )
                    )
        if memory_store is not None:
            for sess in memory_store.list_sessions()[:12]:
                detail = memory_store.get_session(sess["session_id"])
                msgs = (detail or {}).get("messages") or []
                for idx in range(len(msgs) - 1):
                    if msgs[idx].get("role") == "user" and msgs[idx + 1].get("role") == "assistant":
                        rows.append(
                            json.dumps(
                                {
                                    "messages": [
                                        {"role": "system", "content": sys_msg},
                                        {"role": "user", "content": msgs[idx]["content"]},
                                        {"role": "assistant", "content": msgs[idx + 1]["content"]},
                                    ]
                                },
                                ensure_ascii=False,
                            )
                        )
        return "\n".join(rows)
