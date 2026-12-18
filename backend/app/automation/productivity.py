"""Productivity, weather, webpage reading, and notes/to-do store for JARVIS."""

from __future__ import annotations

import html
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProductivityStore:
    """JSON-backed notes and to-do task manager."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "productivity.json"
        self._lock = threading.Lock()
        self._state: dict[str, list[dict[str, Any]]] = self._load()

    def _load(self) -> dict[str, list[dict[str, Any]]]:
        if not self.path.exists():
            return {"notes": [], "todos": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    "notes": list(data.get("notes", [])),
                    "todos": list(data.get("todos", [])),
                }
        except (OSError, json.JSONDecodeError):
            pass
        return {"notes": [], "todos": []}

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def add_note(self, title: str, content: str) -> dict[str, Any]:
        note = {
            "id": uuid.uuid4().hex[:6],
            "title": title.strip() or "Note",
            "content": content.strip(),
            "created_at": _utc_now_iso(),
        }
        with self._lock:
            self._state["notes"].insert(0, note)
            self._save()
        return dict(note)

    def list_notes(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(n) for n in self._state["notes"]]

    def delete_note(self, id_or_title: str) -> int:
        needle = id_or_title.strip().lower()
        with self._lock:
            before = len(self._state["notes"])
            self._state["notes"] = [
                n
                for n in self._state["notes"]
                if n["id"].lower() != needle and needle not in n["title"].lower()
            ]
            removed = before - len(self._state["notes"])
            if removed:
                self._save()
            return removed

    def add_todo(self, task: str, due: str = "") -> dict[str, Any]:
        item = {
            "id": uuid.uuid4().hex[:6],
            "task": task.strip(),
            "due": due.strip(),
            "done": False,
            "created_at": _utc_now_iso(),
        }
        with self._lock:
            self._state["todos"].insert(0, item)
            self._save()
        return dict(item)

    def list_todos(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(t) for t in self._state["todos"]]

    def toggle_todo(self, id_or_task: str, done: bool | None = True) -> dict[str, Any] | None:
        needle = id_or_task.strip().lower()
        with self._lock:
            for item in self._state["todos"]:
                if item["id"].lower() == needle or needle in item["task"].lower():
                    item["done"] = (not item["done"]) if done is None else done
                    self._save()
                    return dict(item)
        return None

    def delete_todo(self, id_or_task: str) -> int:
        needle = id_or_task.strip().lower()
        with self._lock:
            before = len(self._state["todos"])
            self._state["todos"] = [
                t
                for t in self._state["todos"]
                if t["id"].lower() != needle and needle not in t["task"].lower()
            ]
            removed = before - len(self._state["todos"])
            if removed:
                self._save()
            return removed


def fetch_weather(city: str = "") -> tuple[bool, dict[str, Any]]:
    """Fetch live weather conditions via wttr.in without an API key."""
    location = quote(city.strip()) if city.strip() else ""
    url = f"https://wttr.in/{location}?format=j1"
    try:
        resp = httpx.get(url, timeout=8.0, follow_redirects=True)
        resp.raise_for_status()
        data = resp.json()
        current = (data.get("current_condition") or [{}])[0]
        area = (data.get("nearest_area") or [{}])[0]
        area_name = ((area.get("areaName") or [{}])[0]).get("value") or city or "Your location"
        country = ((area.get("country") or [{}])[0]).get("value") or ""
        desc = ((current.get("weatherDesc") or [{}])[0]).get("value") or ""
        return True, {
            "location": f"{area_name}, {country}".strip(", "),
            "temp_c": current.get("temp_C"),
            "feels_like_c": current.get("FeelsLikeC"),
            "humidity": current.get("humidity"),
            "wind_kmph": current.get("windspeedKmph"),
            "condition": desc,
        }
    except Exception as exc:  # noqa: BLE001
        return False, {"error": str(exc)}


def fetch_webpage_text(url: str, max_chars: int = 5000) -> tuple[bool, dict[str, Any]]:
    """Fetch a public webpage and extract clean readable text."""
    target = url.strip()
    if not target.startswith(("http://", "https://")):
        target = f"https://{target}"
    try:
        resp = httpx.get(
            target,
            timeout=10.0,
            follow_redirects=True,
            headers={"User-Agent": "JARVIS-Assistant/1.0"},
        )
        resp.raise_for_status()
        raw_html = resp.text
        title_match = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.IGNORECASE | re.DOTALL)
        title = html.unescape(title_match.group(1)).strip() if title_match else target
        cleaned = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", html.unescape(cleaned)).strip()
        return True, {
            "url": str(resp.url),
            "title": title,
            "content": cleaned[:max_chars],
        }
    except Exception as exc:  # noqa: BLE001
        return False, {"error": str(exc)}
