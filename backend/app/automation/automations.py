"""Background autonomous routine scheduler for JARVIS."""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable


def _now_local() -> datetime:
    return datetime.now()


def parse_daily_time(raw: str) -> str | None:
    """Normalize '8am', '08:30', '9:15 pm' -> 'HH:MM' 24-hour string."""
    cleaned = re.sub(r"\s+", " ", raw.strip().lower())
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", cleaned)
    if not m:
        return None
    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    meridiem = m.group(3)
    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def compute_next_run(
    schedule_type: str,
    interval_minutes: int = 60,
    daily_time: str = "08:00",
    ref: datetime | None = None,
) -> datetime:
    now = ref or _now_local()
    if schedule_type == "daily_time":
        hh_mm = parse_daily_time(daily_time) or "08:00"
        hour, minute = (int(p) for p in hh_mm.split(":"))
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate
    mins = max(1, int(interval_minutes or 60))
    return (now + timedelta(minutes=mins)).replace(second=0, microsecond=0)


class AutomationEngine:
    """Stores, schedules, and executes recurring natural-language JARVIS routines."""

    def __init__(
        self,
        data_dir: Path,
        runner: Callable[[str], dict[str, Any]] | None = None,
        on_complete: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
        start_thread: bool = True,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "automations.json"
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._runner = runner
        self._on_complete = on_complete
        self._rules: list[dict[str, Any]] = self._load()

        if start_thread:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="jarvis-automation-engine")
            self._thread.start()

    def set_runner(self, runner: Callable[[str], dict[str, Any]]) -> None:
        self._runner = runner

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._rules, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def add_rule(
        self,
        name: str,
        prompt: str,
        schedule_type: str = "interval_minutes",
        interval_minutes: int = 60,
        daily_time: str = "08:00",
        enabled: bool = True,
    ) -> dict[str, Any]:
        stype = "daily_time" if schedule_type == "daily_time" else "interval_minutes"
        norm_daily = parse_daily_time(daily_time) or "08:00"
        mins = max(1, int(interval_minutes or 60))
        next_dt = compute_next_run(stype, interval_minutes=mins, daily_time=norm_daily)

        rule = {
            "id": f"auto-{uuid.uuid4().hex[:6]}",
            "name": name.strip() or prompt.strip()[:40],
            "prompt": prompt.strip(),
            "schedule_type": stype,
            "interval_minutes": mins,
            "daily_time": norm_daily,
            "enabled": bool(enabled),
            "next_run_at": next_dt.isoformat(timespec="seconds"),
            "last_run_at": None,
            "last_status": "idle",
            "last_reply": "",
        }
        with self._lock:
            self._rules.insert(0, rule)
            self._save()
        return dict(rule)

    def list_rules(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._rules]

    def _find_index(self, id_or_name: str) -> int | None:
        needle = id_or_name.strip().lower()
        for idx, r in enumerate(self._rules):
            if r["id"].lower() == needle or r["name"].lower() == needle:
                return idx
        for idx, r in enumerate(self._rules):
            if needle in r["name"].lower():
                return idx
        return None

    def toggle_rule(self, id_or_name: str, enabled: bool | None = None) -> dict[str, Any] | None:
        with self._lock:
            idx = self._find_index(id_or_name)
            if idx is None:
                return None
            rule = self._rules[idx]
            new_state = (not rule["enabled"]) if enabled is None else bool(enabled)
            rule["enabled"] = new_state
            if new_state:
                next_dt = compute_next_run(
                    rule["schedule_type"],
                    interval_minutes=rule.get("interval_minutes", 60),
                    daily_time=rule.get("daily_time", "08:00"),
                )
                rule["next_run_at"] = next_dt.isoformat(timespec="seconds")
            self._save()
            return dict(rule)

    def delete_rule(self, id_or_name: str) -> dict[str, Any] | None:
        with self._lock:
            idx = self._find_index(id_or_name)
            if idx is None:
                return None
            removed = self._rules.pop(idx)
            self._save()
            return dict(removed)

    def _execute_rule(self, rule_id: str, now: datetime | None = None) -> dict[str, Any] | None:
        ref = now or _now_local()
        with self._lock:
            idx = self._find_index(rule_id)
            if idx is None:
                return None
            rule_snapshot = dict(self._rules[idx])

        if self._runner is None:
            outcome = {"success": False, "reply": "Automation runner not initialized."}
        else:
            try:
                outcome = self._runner(rule_snapshot["prompt"])
            except Exception as exc:  # noqa: BLE001
                outcome = {"success": False, "reply": f"Automation error: {exc}"}

        with self._lock:
            idx = self._find_index(rule_id)
            if idx is None:
                return None
            rule = self._rules[idx]
            rule["last_run_at"] = ref.isoformat(timespec="seconds")
            rule["last_status"] = "ok" if outcome.get("success") else "failed"
            rule["last_reply"] = str(outcome.get("reply", ""))[:500]
            next_dt = compute_next_run(
                rule["schedule_type"],
                interval_minutes=rule.get("interval_minutes", 60),
                daily_time=rule.get("daily_time", "08:00"),
                ref=ref,
            )
            rule["next_run_at"] = next_dt.isoformat(timespec="seconds")
            self._save()
            updated = dict(rule)

        if self._on_complete is not None:
            try:
                self._on_complete(updated, outcome)
            except Exception:  # noqa: BLE001
                pass
        return updated

    def run_now(self, id_or_name: str) -> dict[str, Any] | None:
        with self._lock:
            idx = self._find_index(id_or_name)
            if idx is None:
                return None
            rule_id = self._rules[idx]["id"]
        return self._execute_rule(rule_id)

    def check_due(self, now: datetime | None = None) -> list[dict[str, Any]]:
        ref = now or _now_local()
        due_ids: list[str] = []
        with self._lock:
            for rule in self._rules:
                if not rule.get("enabled"):
                    continue
                next_str = rule.get("next_run_at")
                if not next_str:
                    continue
                try:
                    if datetime.fromisoformat(next_str) <= ref:
                        due_ids.append(rule["id"])
                except ValueError:
                    continue

        results: list[dict[str, Any]] = []
        for rid in due_ids:
            updated = self._execute_rule(rid, now=ref)
            if updated is not None:
                results.append(updated)
        return results

    def _loop(self) -> None:
        while not self._stop_event.wait(10.0):
            try:
                self.check_due()
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> None:
        self._stop_event.set()
