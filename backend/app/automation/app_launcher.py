"""Dynamic Windows application discovery and safe launcher."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Callable


@dataclass(frozen=True)
class StartAppEntry:
    """Represents an installed application discovered from Windows StartApps."""

    name: str
    app_id: str


@dataclass(frozen=True)
class AppResolution:
    """Resolved launch target for an application query."""

    display_name: str
    kind: str  # "uri" | "exe" | "appid"
    target: str


_QUERY_ALIASES: dict[str, str] = {
    "calc": "calculator",
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "code": "visual studio code",
    "chrome": "google chrome",
    "edge": "microsoft edge",
    "whats app": "whatsapp",
    "whatss app": "whatsapp",
    "whatssapp": "whatsapp",
    "ppt": "powerpoint",
    "power point": "powerpoint",
    "ms word": "word",
    "ms excel": "excel",
    "ms paint": "paint",
    "files": "file explorer",
    "explorer": "file explorer",
    "this pc": "file explorer",
    "cmd": "command prompt",
    "terminal": "windows terminal",
    "store": "microsoft store",
    "yt": "youtube",
}

_BUILTIN_URIS: dict[str, tuple[str, str]] = {
    "settings": ("Windows Settings", "ms-settings:"),
    "windows settings": ("Windows Settings", "ms-settings:"),
    "microsoft store": ("Microsoft Store", "ms-windows-store:"),
    "recycle bin": ("Recycle Bin", "shell:RecycleBinFolder"),
}

_BUILTIN_EXES: dict[str, tuple[str, str]] = {
    "calculator": ("Calculator", "calc.exe"),
    "notepad": ("Notepad", "notepad.exe"),
    "task manager": ("Task Manager", "taskmgr.exe"),
    "control panel": ("Control Panel", "control.exe"),
    "paint": ("Paint", "mspaint.exe"),
    "snipping tool": ("Snipping Tool", "snippingtool.exe"),
    "command prompt": ("Command Prompt", "cmd.exe"),
    "powershell": ("PowerShell", "powershell.exe"),
    "file explorer": ("File Explorer", "explorer.exe"),
    "windows terminal": ("Windows Terminal", "wt.exe"),
    "vscode": ("Visual Studio Code", "code"),
    "visual studio code": ("Visual Studio Code", "code"),
    "google chrome": ("Google Chrome", "chrome"),
    "microsoft edge": ("Microsoft Edge", "msedge"),
}


def _normalize(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s.+_-]", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _clean_app_query(raw_query: str) -> str:
    q = _normalize(raw_query)
    q = re.sub(r"^(?:the|my)\s+", "", q)
    q = re.sub(r"\s+(?:app|application|program|software|please|for me)$", "", q)
    q = q.strip()
    return _QUERY_ALIASES.get(q, q)


def _fetch_windows_start_apps() -> list[StartAppEntry]:
    if os.name != "nt":
        return []
    ps_script = "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if completed.returncode != 0 or not completed.stdout.strip():
            return []
        data = json.loads(completed.stdout)
        if isinstance(data, dict):
            data = [data]
        entries: list[StartAppEntry] = []
        for item in data:
            name = str(item.get("Name") or "").strip()
            app_id = str(item.get("AppID") or "").strip()
            if name and app_id:
                entries.append(StartAppEntry(name=name, app_id=app_id))
        return entries
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return []


class AppLauncher:
    """Discovers and launches installed desktop and Store applications."""

    def __init__(
        self,
        catalog_provider: Callable[[], list[StartAppEntry]] | None = None,
        cache_ttl_seconds: float = 120.0,
    ) -> None:
        self._catalog_provider = catalog_provider or _fetch_windows_start_apps
        self._cache_ttl = cache_ttl_seconds
        self._cache: list[StartAppEntry] = []
        self._cache_time: float = 0.0
        self._lock = threading.Lock()

    def get_catalog(self, force_refresh: bool = False) -> list[StartAppEntry]:
        with self._lock:
            now = time.monotonic()
            if force_refresh or not self._cache or (now - self._cache_time) > self._cache_ttl:
                self._cache = self._catalog_provider()
                self._cache_time = now
            return list(self._cache)

    def resolve(self, raw_query: str) -> AppResolution | None:
        """Resolve any user app name to an installed URI, executable, or Windows AppID."""
        query = _clean_app_query(raw_query)
        if not query:
            return None

        if query in _BUILTIN_URIS:
            label, uri = _BUILTIN_URIS[query]
            return AppResolution(display_name=label, kind="uri", target=uri)

        if query == "whatsapp" and os.name == "nt":
            # Prefer Windows WhatsApp Desktop protocol if StartApps shows WhatsApp or protocol exists.
            catalog = self.get_catalog()
            for entry in catalog:
                if _compact(entry.name) == "whatsapp":
                    return AppResolution(display_name=entry.name, kind="appid", target=entry.app_id)

        # Match dynamically against Windows StartApps catalog first for accurate app names/UWP apps.
        match = self._match_catalog(query, self.get_catalog())
        if match is not None:
            return AppResolution(display_name=match.name, kind="appid", target=match.app_id)

        # Check built-in desktop executables verified to exist on PATH or system32.
        if query in _BUILTIN_EXES:
            label, exe = _BUILTIN_EXES[query]
            resolved_exe = shutil.which(exe)
            if resolved_exe:
                return AppResolution(display_name=label, kind="exe", target=resolved_exe)

        # Direct PATH executable lookup (e.g. "git", "python", "vlc", "obs64").
        direct_exe = shutil.which(query) or shutil.which(f"{query}.exe")
        if direct_exe:
            return AppResolution(display_name=raw_query.strip(), kind="exe", target=direct_exe)

        return None

    @staticmethod
    def _match_catalog(query: str, catalog: list[StartAppEntry]) -> StartAppEntry | None:
        if not catalog:
            return None

        q_norm = _normalize(query)
        q_compact = _compact(query)

        # 1. Exact normalized name match
        for entry in catalog:
            if _normalize(entry.name) == q_norm:
                return entry

        # 2. Exact spaceless match ("whats app" -> "WhatsApp", "power point" -> "PowerPoint")
        for entry in catalog:
            if _compact(entry.name) == q_compact:
                return entry

        # 3. Prefix or whole-word match (prefer shortest matching app name)
        word_pattern = re.compile(rf"(?:^|\b){re.escape(q_norm)}(?:\b|$)")
        prefix_matches = [
            entry
            for entry in catalog
            if _normalize(entry.name).startswith(q_norm) or word_pattern.search(_normalize(entry.name))
        ]
        if prefix_matches:
            prefix_matches.sort(key=lambda e: len(e.name))
            return prefix_matches[0]

        # 4. Compact substring match for single-word queries >= 4 chars
        if len(q_compact) >= 4:
            substr_matches = [entry for entry in catalog if q_compact in _compact(entry.name)]
            if substr_matches:
                substr_matches.sort(key=lambda e: len(e.name))
                return substr_matches[0]

        # 5. Fuzzy typo recovery ("whatss app" -> "WhatsApp", "caluclator" -> "Calculator")
        best_entry: StartAppEntry | None = None
        best_score = 0.0
        for entry in catalog:
            score = SequenceMatcher(None, q_compact, _compact(entry.name)).ratio()
            if score > best_score:
                best_score = score
                best_entry = entry
        if best_entry is not None and best_score >= 0.80:
            return best_entry

        return None

    @staticmethod
    def launch_resolution(resolution: AppResolution) -> None:
        """Execute a resolved launch target."""
        if resolution.kind == "uri":
            if hasattr(os, "startfile"):
                os.startfile(resolution.target)
                return
            raise OSError("URI launching is only supported on Windows.")

        if resolution.kind == "appid":
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{resolution.target}"])
            return

        subprocess.Popen([resolution.target])
