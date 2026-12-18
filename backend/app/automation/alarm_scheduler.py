"""Persistent local alarm, timer, and reminder scheduler (no admin privileges required)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

try:
    import winsound
except ImportError:  # pragma: no cover
    winsound = None  # type: ignore[assignment]


def parse_alarm_time(time_expr: str, now: datetime | None = None) -> datetime | None:
    """Parse ISO datetimes or friendly expressions like 'tomorrow 7am', '7:30 pm', 'in 15 minutes'."""
    ref = now or datetime.now()
    raw = time_expr.strip()
    if not raw:
        return None

    # 1. ISO format
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone().replace(tzinfo=None)
        return parsed
    except ValueError:
        pass

    lower = re.sub(r"\s+", " ", raw.lower())

    # 2. Relative: "in 10 minutes", "in 2 hours", "in 30 seconds"
    rel = re.match(r"^(?:in\s+)?(\d+)\s*(second|sec|seconds|secs|minute|min|minutes|mins|hour|hr|hours|hrs)$", lower)
    if rel:
        amount = int(rel.group(1))
        unit = rel.group(2)
        if unit.startswith("sec"):
            return ref + timedelta(seconds=amount)
        if unit.startswith("min"):
            return ref + timedelta(minutes=amount)
        return ref + timedelta(hours=amount)

    # 3. Clock time with optional "today" / "tomorrow"
    day_offset = 0
    explicit_day = False
    if "tomorrow" in lower or "kal" in lower:
        day_offset = 1
        explicit_day = True
        lower = lower.replace("tomorrow", "").replace("kal", "").strip()
    elif "today" in lower or "aaj" in lower:
        explicit_day = True
        lower = lower.replace("today", "").replace("aaj", "").strip()

    lower = re.sub(r"^(?:at|for|on)\s+", "", lower).strip()
    time_match = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", lower)
    if not time_match:
        return None

    hour = int(time_match.group(1))
    minute = int(time_match.group(2) or 0)
    meridiem = time_match.group(3)

    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None

    candidate = (ref + timedelta(days=day_offset)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    if not explicit_day and candidate <= ref:
        candidate += timedelta(days=1)
    return candidate


def _trigger_windows_alert(label: str, kind: str) -> None:
    """Play alarm sound and show a non-blocking Windows notification popup."""
    alarm_wav = Path(r"C:\Windows\Media\Alarm01.wav")
    if winsound is not None:
        try:
            if alarm_wav.exists():
                winsound.PlaySound(str(alarm_wav), winsound.SND_FILENAME | winsound.SND_ASYNC)
            else:
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except RuntimeError:
            pass

    if os.name == "nt":
        safe_title = f"JARVIS {kind.title()}".replace("'", "''")
        safe_msg = label.replace("'", "''")
        ps_notify = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
            "$n = New-Object System.Windows.Forms.NotifyIcon; "
            "$n.Icon = [System.Drawing.SystemIcons]::Information; "
            "$n.Visible = $true; "
            f"$n.ShowBalloonTip(8000, '{safe_title}', '{safe_msg}', [System.Windows.Forms.ToolTipIcon]::Info); "
            "Start-Sleep -Seconds 9; $n.Dispose()"
        )
        try:
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_notify],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass


class AlarmScheduler:
    """Stores and fires alarms, timers, and reminders across restarts."""

    def __init__(
        self,
        data_dir: Path,
        on_fire: Callable[[dict[str, Any]], None] | None = None,
        start_thread: bool = True,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.alarms_path = self.data_dir / "alarms.json"
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._on_fire = on_fire or (lambda entry: _trigger_windows_alert(entry["label"], entry["kind"]))
        self._alarms: list[dict[str, Any]] = self._load()

        if start_thread:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="jarvis-alarm-scheduler")
            self._thread.start()

    def _load(self) -> list[dict[str, Any]]:
        if not self.alarms_path.exists():
            return []
        try:
            data = json.loads(self.alarms_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self) -> None:
        tmp = self.alarms_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._alarms, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.alarms_path)

    def add_alarm(self, trigger_at: datetime, label: str, kind: str = "alarm") -> dict[str, Any]:
        entry = {
            "id": uuid.uuid4().hex[:8],
            "kind": kind,
            "label": label.strip() or f"JARVIS {kind}",
            "trigger_at": trigger_at.isoformat(timespec="seconds"),
            "fired": False,
        }
        with self._lock:
            self._alarms.append(entry)
            self._save()
        return dict(entry)

    def list_alarms(self, include_fired: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            items = [
                dict(a)
                for a in self._alarms
                if include_fired or not a.get("fired", False)
            ]
        items.sort(key=lambda item: item["trigger_at"])
        return items

    def cancel_alarm(self, alarm_id_or_label: str) -> int:
        needle = alarm_id_or_label.strip().lower()
        with self._lock:
            before = len(self._alarms)
            if needle in {"all", "*"}:
                self._alarms = [a for a in self._alarms if a.get("fired", False)]
            else:
                self._alarms = [
                    a
                    for a in self._alarms
                    if a.get("fired", False)
                    or (a["id"].lower() != needle and needle not in a["label"].lower())
                ]
            removed = before - len(self._alarms)
            if removed:
                self._save()
            return removed

    def check_due(self, now: datetime | None = None) -> list[dict[str, Any]]:
        ref = now or datetime.now()
        due: list[dict[str, Any]] = []
        with self._lock:
            changed = False
            for entry in self._alarms:
                if entry.get("fired"):
                    continue
                trigger_dt = datetime.fromisoformat(entry["trigger_at"])
                if trigger_dt <= ref:
                    entry["fired"] = True
                    due.append(dict(entry))
                    changed = True
            if changed:
                self._save()
        for entry in due:
            self._on_fire(entry)
        return due

    def _loop(self) -> None:
        while not self._stop_event.wait(1.0):
            try:
                self.check_due()
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> None:
        self._stop_event.set()
