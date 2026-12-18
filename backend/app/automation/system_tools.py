"""Full-PC automation tools for the JARVIS autonomous agent."""

from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import shutil
import subprocess
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

from app.automation.alarm_scheduler import AlarmScheduler, parse_alarm_time
from app.automation.app_launcher import AppLauncher
from app.automation.automations import AutomationEngine
from app.automation.extra_functions import (
    calculate_expression,
    cleanup_temp_files,
    generate_password_or_pin,
    network_diagnostics,
    notify_and_speak,
    power_plan_control,
    toggle_dark_mode,
    window_layout_control,
)
from app.automation.full_pc_access import (
    archive_files,
    inspect_ui_elements,
    manage_devices,
    manage_services,
    manage_startup_and_env,
    path_info_or_rename,
    registry_control,
    run_elevated_powershell,
)
from app.automation.laptop_controls import (
    click_ui_element,
    empty_recycle_bin,
    get_full_telemetry,
    list_processes,
    mouse_control,
    open_windows_setting,
    wifi_control,
    winget_packages,
)
from app.automation.messaging import MessagingService
from app.automation.productivity import ProductivityStore, fetch_weather, fetch_webpage_text
from app.models.schemas import ActionResult
from app.utils.helpers import build_google_search_url, build_youtube_search_url, resolve_website_url
from app.vision.screen_analyzer import (
    capture_and_inspect_screen,
    extract_text_from_image,
    inspect_image_visuals,
    try_multimodal_vision,
)

_PROTECTED_PROCESS_NAMES = {
    "system",
    "idle",
    "smss",
    "csrss",
    "wininit",
    "winlogon",
    "services",
    "lsass",
    "svchost",
    "dwm",
    "explorer",
    "audiodg",
    "fontdrvhost",
    "memory compression",
}

_PROTECTED_WRITE_PREFIXES = (
    "c:\\windows",
    "c:\\program files",
    "c:\\program files (x86)",
)

_DESTRUCTIVE_PS_PATTERNS = (
    r"\bformat-volume\b",
    r"\bclear-disk\b",
    r"\bdiskpart\b",
    r"\bbcdedit\b",
    r"\bcipher\s+/w",
    r"\bremove-item\b.*(?:c:\\windows|c:\\\s|c:\\\*)",
    r"\breg\s+delete\s+hklm",
)

_VK_MEDIA_CODES = {
    "volume_up": 0xAF,
    "volume_down": 0xAE,
    "mute": 0xAD,
    "next_track": 0xB0,
    "prev_track": 0xB1,
    "stop_media": 0xB2,
    "play_pause": 0xB3,
}


def resolve_user_path(raw_path: str | None) -> Path:
    """Resolve friendly folder names (Desktop, Documents, Downloads, Pictures, Home) or file paths."""
    home = Path.home()
    if not raw_path or not raw_path.strip():
        return home

    cleaned = raw_path.strip().strip('"').strip("'")
    lowered = cleaned.lower().replace("/", "\\")

    alias_roots: dict[str, Path] = {
        "home": home,
        "~": home,
        "desktop": home / "Desktop",
        "documents": home / "Documents",
        "docs": home / "Documents",
        "downloads": home / "Downloads",
        "pictures": home / "Pictures",
        "screenshots": home / "Pictures" / "JARVIS_Screenshots",
        "videos": home / "Videos",
        "music": home / "Music",
    }

    for alias, root in alias_roots.items():
        if lowered == alias:
            return root
        prefix = f"{alias}\\"
        if lowered.startswith(prefix):
            return root / cleaned[len(prefix) :]

    if re.fullmatch(r"[a-z]:", lowered):
        return Path(f"{cleaned.upper()}\\")

    expanded = Path(os.path.expandvars(os.path.expanduser(cleaned)))
    if not expanded.is_absolute():
        return home / expanded
    return expanded


def _is_protected_system_path(path: Path) -> bool:
    normalized = str(path.resolve()).lower()
    return any(normalized.startswith(prefix) for prefix in _PROTECTED_WRITE_PREFIXES)


class SystemTools:
    """Executes real computer, browser, file-system, and PowerShell actions on Windows."""

    def __init__(
        self,
        automation_enabled: bool = True,
        app_launcher: AppLauncher | None = None,
        alarm_scheduler: AlarmScheduler | None = None,
        messaging: MessagingService | None = None,
        productivity: ProductivityStore | None = None,
        automations: AutomationEngine | None = None,
        memory: Any | None = None,
        groq_client: Any | None = None,
    ) -> None:
        self.automation_enabled = automation_enabled
        self.app_launcher = app_launcher or AppLauncher()
        self.alarm_scheduler = alarm_scheduler
        self.messaging = messaging
        self.productivity = productivity
        self.automations = automations
        self.memory = memory
        self.groq_client = groq_client

    def _has_permission(self, key: str) -> bool:
        if self.memory is None or not hasattr(self.memory, "get_permissions"):
            return True
        return bool(self.memory.get_permissions().get(key, True))

    @staticmethod
    def _planned(action_type: str, target: str, detail: str, url: str | None = None) -> tuple[dict[str, Any], ActionResult]:
        action = ActionResult(type=action_type, target=target, status="planned", detail=detail, url=url)
        return {"ok": True, "status": "planned", "detail": detail, "url": url}, action

    def open_application(self, app_name: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        resolution = self.app_launcher.resolve(app_name)
        if resolution is None:
            fallback_url = resolve_website_url(app_name)
            if fallback_url:
                return self.open_url(fallback_url, execute=execute)
            detail = f"No installed application or website matched '{app_name}'."
            return {"ok": False, "error": detail}, ActionResult(
                type="open_app", target=app_name, status="failed", detail=detail
            )

        if not execute or not self.automation_enabled:
            return self._planned("open_app", resolution.display_name, f"Prepared launch for {resolution.display_name}.")

        try:
            self.app_launcher.launch_resolution(resolution)
            detail = f"Launched {resolution.display_name}."
            return {"ok": True, "app": resolution.display_name, "detail": detail}, ActionResult(
                type="open_app", target=resolution.display_name, status="executed", detail=detail
            )
        except OSError as exc:
            detail = f"Failed to launch {resolution.display_name}: {exc}"
            return {"ok": False, "error": detail}, ActionResult(
                type="open_app", target=resolution.display_name, status="failed", detail=detail
            )

    def close_application(self, app_name: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        cleaned = re.sub(r"\.exe$", "", app_name.strip().lower())
        if not cleaned or cleaned in _PROTECTED_PROCESS_NAMES:
            detail = f"Refusing to terminate protected or invalid process '{app_name}'."
            return {"ok": False, "error": detail}, ActionResult(
                type="close_app", target=app_name, status="skipped", detail=detail
            )

        if not execute or not self.automation_enabled:
            return self._planned("close_app", app_name, f"Prepared close command for {app_name}.")

        ps_cmd = (
            "$procs = Get-Process | Where-Object { $_.ProcessName -like '*"
            + cleaned.replace("'", "")
            + "*' -or $_.MainWindowTitle -like '*"
            + cleaned.replace("'", "")
            + "*' }; "
            "if (-not $procs) { Write-Output 'NOT_RUNNING'; exit 0 }; "
            "$count = ($procs | Measure-Object).Count; "
            "$procs | Stop-Process -Force -ErrorAction SilentlyContinue; "
            "Write-Output \"STOPPED:$count\""
        )
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        out = completed.stdout.strip()
        if "STOPPED:" in out:
            detail = f"Closed {app_name} ({out})."
            return {"ok": True, "detail": detail}, ActionResult(
                type="close_app", target=app_name, status="executed", detail=detail
            )
        detail = f"No running process found matching '{app_name}'."
        return {"ok": False, "detail": detail}, ActionResult(
            type="close_app", target=app_name, status="failed", detail=detail
        )

    def open_url(self, target: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        url = resolve_website_url(target)
        if not url:
            detail = f"Could not resolve '{target}' to a valid website URL."
            return {"ok": False, "error": detail}, ActionResult(
                type="open_website", target=target, status="failed", detail=detail
            )
        if not execute or not self.automation_enabled:
            return self._planned("open_website", target, f"Prepared link for {target}.", url=url)
        opened = webbrowser.open(url, new=2)
        detail = f"Opened {url} in your browser."
        return {"ok": True, "url": url, "detail": detail}, ActionResult(
            type="open_website",
            target=target,
            status="executed" if opened else "planned",
            detail=detail,
            url=url,
        )

    def search_youtube(self, query: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        url = build_youtube_search_url(query)
        if not execute or not self.automation_enabled:
            return self._planned("youtube_search", f"YouTube: {query}", f"Prepared YouTube search for '{query}'.", url=url)
        opened = webbrowser.open(url, new=2)
        detail = f"Opened YouTube search for '{query}'."
        return {"ok": True, "url": url, "detail": detail}, ActionResult(
            type="youtube_search",
            target=f"YouTube: {query}",
            status="executed" if opened else "planned",
            detail=detail,
            url=url,
        )

    def search_google(self, query: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        url = build_google_search_url(query)
        if not execute or not self.automation_enabled:
            return self._planned("google_search", f"Google: {query}", f"Prepared Google search for '{query}'.", url=url)
        opened = webbrowser.open(url, new=2)
        detail = f"Opened Google search for '{query}'."
        return {"ok": True, "url": url, "detail": detail}, ActionResult(
            type="google_search",
            target=f"Google: {query}",
            status="executed" if opened else "planned",
            detail=detail,
            url=url,
        )

    def list_directory(self, path: str = "desktop", max_items: int = 40) -> tuple[dict[str, Any], ActionResult]:
        target_dir = resolve_user_path(path)
        if not target_dir.exists() or not target_dir.is_dir():
            detail = f"Directory not found: {target_dir}"
            return {"ok": False, "error": detail}, ActionResult(
                type="list_directory", target=str(target_dir), status="failed", detail=detail
            )
        items = []
        for entry in sorted(target_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:max_items]:
            items.append(
                {
                    "name": entry.name,
                    "type": "folder" if entry.is_dir() else "file",
                    "size_bytes": entry.stat().st_size if entry.is_file() else None,
                }
            )
        detail = f"Listed {len(items)} item(s) in {target_dir}."
        return {"ok": True, "path": str(target_dir), "items": items}, ActionResult(
            type="list_directory", target=str(target_dir), status="executed", detail=detail
        )

    def create_folder(self, path: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        target_dir = resolve_user_path(path)
        if _is_protected_system_path(target_dir):
            detail = f"Refusing to modify protected system path: {target_dir}"
            return {"ok": False, "error": detail}, ActionResult(
                type="create_folder", target=str(target_dir), status="skipped", detail=detail
            )
        if not execute or not self.automation_enabled:
            return self._planned("create_folder", str(target_dir), f"Prepared folder creation: {target_dir}")
        target_dir.mkdir(parents=True, exist_ok=True)
        detail = f"Created folder at {target_dir}."
        return {"ok": True, "path": str(target_dir), "detail": detail}, ActionResult(
            type="create_folder", target=str(target_dir), status="executed", detail=detail
        )

    def write_text_file(
        self, path: str, content: str, append: bool = False, execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        target_file = resolve_user_path(path)
        if _is_protected_system_path(target_file):
            detail = f"Refusing to write inside protected system path: {target_file}"
            return {"ok": False, "error": detail}, ActionResult(
                type="write_file", target=str(target_file), status="skipped", detail=detail
            )
        if not execute or not self.automation_enabled:
            return self._planned("write_file", str(target_file), f"Prepared writing file: {target_file}")
        target_file.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with target_file.open(mode, encoding="utf-8") as handle:
            handle.write(content)
        detail = f"Saved {target_file}."
        return {"ok": True, "path": str(target_file), "detail": detail}, ActionResult(
            type="write_file", target=str(target_file), status="executed", detail=detail
        )

    def read_text_file(self, path: str, max_chars: int = 4000) -> tuple[dict[str, Any], ActionResult]:
        target_file = resolve_user_path(path)
        if not target_file.exists() or not target_file.is_file():
            detail = f"File not found: {target_file}"
            return {"ok": False, "error": detail}, ActionResult(
                type="read_file", target=str(target_file), status="failed", detail=detail
            )
        text = target_file.read_text(encoding="utf-8", errors="replace")[:max_chars]
        detail = f"Read {len(text)} character(s) from {target_file.name}."
        return {"ok": True, "path": str(target_file), "content": text}, ActionResult(
            type="read_file", target=str(target_file), status="executed", detail=detail
        )

    def find_files(
        self, query: str, folder: str = "home", max_results: int = 20
    ) -> tuple[dict[str, Any], ActionResult]:
        scope = folder.strip().lower()
        base = resolve_user_path(folder)
        if scope == "all":
            drives = get_full_telemetry().get("drives") or []
            search_roots = [Path(f"{d['DeviceID']}\\") for d in drives if d.get("DeviceID")]
            if not search_roots:
                search_roots = [Path.home()]
        elif scope in {"", "home", "~"}:
            search_roots = [Path.home() / name for name in ("Desktop", "Documents", "Downloads", "OneDrive") if (Path.home() / name).exists()]
        else:
            search_roots = [base]
        needle = query.strip().lower()
        matches: list[str] = []
        skip_dirs = {
            "node_modules",
            ".git",
            "venv",
            ".venv",
            "__pycache__",
            "AppData",
            "$Recycle.Bin",
            "System Volume Information",
            "Windows",
            "ProgramData",
        }

        for root in search_roots:
            if not root.exists():
                continue
            for current_root, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if d not in skip_dirs]
                for item in [*dirs, *files]:
                    lowered = item.lower()
                    matched = (
                        lowered.endswith(needle[1:])
                        if needle.startswith("*.")
                        else needle in lowered
                    )
                    if matched:
                        matches.append(str(Path(current_root) / item))
                        if len(matches) >= max_results:
                            break
                if len(matches) >= max_results:
                    break
            if len(matches) >= max_results:
                break

        detail = f"Found {len(matches)} match(es) for '{query}'."
        return {"ok": True, "matches": matches}, ActionResult(
            type="find_files", target=query, status="executed", detail=detail
        )

    def take_screenshot(self, filename: str | None = None, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        screenshots_dir = Path.home() / "Pictures" / "JARVIS_Screenshots"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        name = (filename or f"screenshot_{stamp}.png").strip()
        if not name.lower().endswith(".png"):
            name += ".png"
        out_path = screenshots_dir / Path(name).name

        if not execute or not self.automation_enabled:
            return self._planned("screenshot", str(out_path), f"Prepared screenshot capture to {out_path}")

        screenshots_dir.mkdir(parents=True, exist_ok=True)
        escaped_path = str(out_path).replace("'", "''")
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
            "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
            "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height); "
            "$g = [System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
            f"$bmp.Save('{escaped_path}', [System.Drawing.Imaging.ImageFormat]::Png); "
            "$g.Dispose(); $bmp.Dispose()"
        )
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if completed.returncode == 0 and out_path.exists():
            detail = f"Saved screenshot to {out_path}"
            return {"ok": True, "path": str(out_path), "detail": detail}, ActionResult(
                type="screenshot", target=str(out_path), status="executed", detail=detail
            )
        detail = f"Screenshot failed: {completed.stderr.strip() or 'unknown error'}"
        return {"ok": False, "error": detail}, ActionResult(
            type="screenshot", target=str(out_path), status="failed", detail=detail
        )

    def get_system_status(self) -> tuple[dict[str, Any], ActionResult]:
        tel = get_full_telemetry()
        if tel.get("ok"):
            drives = tel.get("drives") or []
            c_drv = next((d for d in drives if d.get("DeviceID") == "C:"), drives[0] if drives else {})
            info = {
                "time": datetime.now().strftime("%Y-%m-%d %I:%M %p").lstrip("0"),
                "cpu_percent": tel.get("cpu_percent"),
                "ram_total_gb": tel.get("ram_total_gb"),
                "ram_free_gb": tel.get("ram_free_gb"),
                "disk_c_free_gb": c_drv.get("free_gb"),
                "disk_c_total_gb": c_drv.get("total_gb"),
                "battery_percent": tel.get("battery_percent"),
                "wifi_ssid": tel.get("wifi_ssid"),
            }
            detail = (
                f"CPU {info['cpu_percent']}% | "
                f"RAM {info['ram_free_gb']}/{info['ram_total_gb']} GB free | "
                f"C: {info['disk_c_free_gb']}/{info['disk_c_total_gb']} GB free"
            )
            return {"ok": True, "system": info}, ActionResult(
                type="system_info", target="PC Status", status="executed", detail=detail
            )
        detail = f"Could not query system status: {tel.get('error', 'unknown error')}"
        return {"ok": False, "error": detail}, ActionResult(
            type="system_info", target="PC Status", status="failed", detail=detail
        )

    def media_control(self, action: str, steps: int = 2, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        key = action.strip().lower()
        vk = _VK_MEDIA_CODES.get(key)
        if vk is None:
            detail = f"Unsupported media action '{action}'. Supported: {', '.join(_VK_MEDIA_CODES)}."
            return {"ok": False, "error": detail}, ActionResult(
                type="media_control", target=action, status="failed", detail=detail
            )
        if not execute or not self.automation_enabled:
            return self._planned("media_control", key, f"Prepared media action: {key}")

        if os.name == "nt" and hasattr(ctypes, "windll"):
            repeat = max(1, min(steps, 10)) if key in {"volume_up", "volume_down"} else 1
            for _ in range(repeat):
                ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
                ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
            detail = f"Executed media control: {key}."
            return {"ok": True, "detail": detail}, ActionResult(
                type="media_control", target=key, status="executed", detail=detail
            )
        detail = "Media key control requires Windows."
        return {"ok": False, "error": detail}, ActionResult(
            type="media_control", target=key, status="failed", detail=detail
        )

    def set_alarm(
        self,
        time_expression: str,
        label: str = "JARVIS Alarm",
        kind: str = "alarm",
        execute: bool = True,
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.alarm_scheduler is None:
            detail = "Alarm scheduler is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="set_alarm", target=time_expression, status="failed", detail=detail
            )
        trigger_dt = parse_alarm_time(time_expression)
        if trigger_dt is None:
            detail = f"Could not understand time expression '{time_expression}'."
            return {"ok": False, "error": detail}, ActionResult(
                type="set_alarm", target=time_expression, status="failed", detail=detail
            )
        formatted = trigger_dt.strftime("%a, %d %b %Y at %I:%M %p").lstrip("0")
        if not execute or not self.automation_enabled:
            return self._planned("set_alarm", formatted, f"Prepared {kind} '{label}' for {formatted}.")

        entry = self.alarm_scheduler.add_alarm(trigger_dt, label=label, kind=kind)
        detail = f"Scheduled {kind} '{entry['label']}' for {formatted} (ID: {entry['id']})."
        return {"ok": True, "alarm": entry, "formatted_time": formatted}, ActionResult(
            type="set_alarm", target=formatted, status="executed", detail=detail
        )

    def list_alarms(self) -> tuple[dict[str, Any], ActionResult]:
        if self.alarm_scheduler is None:
            return {"ok": False, "error": "Alarm scheduler not initialized."}, ActionResult(
                type="list_alarms", target="Alarms", status="failed", detail="Alarm scheduler not initialized."
            )
        alarms = self.alarm_scheduler.list_alarms()
        detail = f"{len(alarms)} active alarm(s)/timer(s)."
        return {"ok": True, "alarms": alarms}, ActionResult(
            type="list_alarms", target="Alarms", status="executed", detail=detail
        )

    def cancel_alarm(self, alarm_id_or_label: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        if self.alarm_scheduler is None:
            return {"ok": False, "error": "Alarm scheduler not initialized."}, ActionResult(
                type="cancel_alarm", target=alarm_id_or_label, status="failed", detail="Alarm scheduler not initialized."
            )
        if not execute or not self.automation_enabled:
            return self._planned("cancel_alarm", alarm_id_or_label, f"Prepared cancel for '{alarm_id_or_label}'.")
        removed = self.alarm_scheduler.cancel_alarm(alarm_id_or_label)
        detail = f"Cancelled {removed} alarm(s) matching '{alarm_id_or_label}'."
        return {"ok": removed > 0, "removed": removed, "detail": detail}, ActionResult(
            type="cancel_alarm",
            target=alarm_id_or_label,
            status="executed" if removed > 0 else "failed",
            detail=detail,
        )

    def save_contact(self, name: str, phone: str = "", email: str = "") -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="save_contact", target=name, status="failed", detail=detail
            )
        entry = self.messaging.contacts.save_contact(name=name, phone=phone, email=email)
        info = ", ".join(part for part in (entry.get("phone"), entry.get("email")) if part) or "saved"
        detail = f"Saved contact {entry['name']} ({info})."
        return {"ok": True, "contact": entry}, ActionResult(
            type="save_contact", target=entry["name"], status="executed", detail=detail
        )

    def list_contacts(self) -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="list_contacts", target="Contacts", status="failed", detail=detail
            )
        contacts = self.messaging.contacts.list_contacts()
        detail = f"Loaded {len(contacts)} saved contact(s)."
        return {"ok": True, "contacts": contacts}, ActionResult(
            type="list_contacts", target="Contacts", status="executed", detail=detail
        )

    def prepare_message(
        self,
        recipient: str,
        message: str,
        channel: str = "whatsapp",
        subject: str = "",
        contact_target: str = "",
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="message_draft", target=recipient, status="failed", detail=detail
            )
        return self.messaging.prepare_message(
            recipient=recipient,
            message=message,
            channel=channel,
            subject=subject,
            contact_target=contact_target,
        )

    def confirm_send_message(
        self, draft_id: str | None = None, auto_submit: bool = True, execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="send_message", target="Message", status="failed", detail=detail
            )
        return self.messaging.confirm_and_send(draft_id=draft_id or None, auto_submit=auto_submit, execute=execute)

    def cancel_pending_message(self, draft_id: str | None = None) -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="cancel_message", target="Message", status="failed", detail=detail
            )
        return self.messaging.cancel_draft(draft_id=draft_id or None)

    def send_message_direct(
        self,
        recipient: str,
        message: str,
        channel: str = "whatsapp",
        subject: str = "",
        contact_target: str = "",
        auto_submit: bool = True,
        execute: bool = True,
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="send_message", target=recipient, status="failed", detail=detail
            )
        return self.messaging.send_message_direct(
            recipient=recipient,
            message=message,
            channel=channel,
            subject=subject,
            contact_target=contact_target,
            auto_submit=auto_submit,
            execute=execute,
        )

    def manage_whatsapp_chat(
        self, contact_name: str, action: str = "clear", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="whatsapp_chat", target=contact_name, status="failed", detail=detail
            )
        return self.messaging.manage_whatsapp_chat(
            contact_name=contact_name,
            action=action,
            execute=execute and self.automation_enabled,
        )

    def edit_contact(
        self, current_name: str, new_name: str = "", phone: str = "", email: str = ""
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="edit_contact", target=current_name, status="failed", detail=detail
            )
        updated = self.messaging.contacts.edit_contact(
            current_name=current_name,
            new_name=new_name,
            new_phone=phone,
            new_email=email,
        )
        if updated is None:
            detail = f"Contact '{current_name}' not found."
            return {"ok": False, "error": detail}, ActionResult(
                type="edit_contact", target=current_name, status="failed", detail=detail
            )
        info = ", ".join(p for p in (updated.get("phone"), updated.get("email")) if p) or "updated"
        detail = f"Updated contact {updated['name']} ({info})."
        return {"ok": True, "contact": updated}, ActionResult(
            type="edit_contact", target=updated["name"], status="executed", detail=detail
        )

    def delete_contact(self, name_or_phone: str) -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="delete_contact", target=name_or_phone, status="failed", detail=detail
            )
        removed = self.messaging.contacts.delete_contact(name_or_phone)
        if removed is None:
            detail = f"Contact '{name_or_phone}' not found."
            return {"ok": False, "error": detail}, ActionResult(
                type="delete_contact", target=name_or_phone, status="failed", detail=detail
            )
        detail = f"Deleted contact '{removed['name']}'."
        return {"ok": True, "deleted": removed}, ActionResult(
            type="delete_contact", target=removed["name"], status="executed", detail=detail
        )

    def whatsapp_action(
        self, action: str, target: str = "", extra: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.messaging is None:
            detail = "Messaging service is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="whatsapp_action", target=target or action, status="failed", detail=detail
            )
        resolved_extra = str(resolve_user_path(extra)) if action.strip().lower() == "send_file" and extra else extra
        return self.messaging.whatsapp_action(
            action=action,
            target=target,
            extra=resolved_extra,
            execute=execute and self.automation_enabled,
        )

    def analyze_screen(
        self, image_path: str = "", question: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        vision_prompt = question.strip() or (
            "Describe visible objects, graphics, icons, UI layout, and text in this screenshot concisely."
        )
        if image_path.strip():
            target_img = resolve_user_path(image_path)
            ok, text = extract_text_from_image(target_img)
            visuals = inspect_image_visuals(target_img)
            ai_desc = try_multimodal_vision(target_img, prompt=vision_prompt, groq_client=self.groq_client)
            detail = (
                f"Analyzed {target_img.name} ({len(text)} OCR chars"
                + (", +AI vision" if ai_desc else "")
                + ")."
                if ok
                else f"OCR failed: {text}"
            )
            return {
                "ok": ok,
                "path": str(target_img),
                "visuals": visuals,
                "vision_description": ai_desc,
                "text": text[:5000],
            }, ActionResult(
                type="vision_ocr",
                target=target_img.name,
                status="executed" if ok else "failed",
                detail=detail,
            )

        if not execute or not self.automation_enabled:
            return self._planned(
                "vision_ocr",
                "Current Screen",
                "Prepared live screen capture + OCR, bitmap visuals, and UI control inspection.",
            )

        img_path = Path.home() / "Pictures" / "JARVIS_Screenshots" / "jarvis_vision_latest.png"
        snap = capture_and_inspect_screen(img_path)
        if not snap.get("ok"):
            detail = f"Screen capture failed: {snap.get('error', 'unknown error')}"
            return {"ok": False, "error": detail}, ActionResult(
                type="vision_ocr", target="Current Screen", status="failed", detail=detail
            )

        ocr_text = str(snap.get("ocr_text") or "")
        visuals = {
            "width": snap.get("width"),
            "height": snap.get("height"),
            "avg_rgb": snap.get("avg_rgb"),
            "avg_luma": snap.get("avg_luma"),
            "theme": snap.get("theme"),
        }
        windows = snap.get("windows") or []
        ai_desc = try_multimodal_vision(img_path, prompt=vision_prompt, groq_client=self.groq_client)
        detail = (
            f"Captured screen ({visuals.get('width', '?')}x{visuals.get('height', '?')}, {len(ocr_text)} OCR chars"
            + (", +AI vision" if ai_desc else "")
            + ")."
        )
        return {
            "ok": True,
            "screenshot_path": str(img_path),
            "visuals": visuals,
            "vision_description": ai_desc,
            "open_windows": windows,
            "screen_text": ocr_text[:5000],
        }, ActionResult(
            type="vision_ocr",
            target="Current Screen",
            status="executed",
            detail=detail,
        )

    def get_weather(self, city: str = "") -> tuple[dict[str, Any], ActionResult]:
        ok, data = fetch_weather(city)
        if ok:
            detail = f"{data['location']}: {data['temp_c']}°C, {data['condition']}"
            return {"ok": True, "weather": data}, ActionResult(
                type="weather", target=data["location"], status="executed", detail=detail
            )
        detail = f"Weather lookup failed: {data.get('error', 'unknown error')}"
        return {"ok": False, "error": detail}, ActionResult(
            type="weather", target=city or "Local", status="failed", detail=detail
        )

    def fetch_webpage(self, url: str) -> tuple[dict[str, Any], ActionResult]:
        ok, data = fetch_webpage_text(url)
        if ok:
            detail = f"Read '{data['title']}' ({len(data['content'])} chars)."
            return {"ok": True, **data}, ActionResult(
                type="web_read", target=data["url"], status="executed", detail=detail, url=data["url"]
            )
        detail = f"Web fetch failed: {data.get('error', 'unknown error')}"
        return {"ok": False, "error": detail}, ActionResult(
            type="web_read", target=url, status="failed", detail=detail
        )

    def get_network_info(self) -> tuple[dict[str, Any], ActionResult]:
        ps_cmd = (
            "$ips = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -ne '127.0.0.1' -and $_.PrefixOrigin -ne 'WellKnown' } | "
            "Select-Object InterfaceAlias, IPAddress; "
            "$wifi = (netsh wlan show interfaces | Select-String 'SSID\\s*:' | Select-Object -First 1) -replace '.*:\\s*',''; "
            "[ordered]@{ wifi_ssid=$wifi.Trim(); ipv4=$ips } | ConvertTo-Json -Compress"
        )
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            info = json.loads(completed.stdout)
            ssid = info.get("wifi_ssid") or "Wired/Unknown"
            detail = f"Network active (Wi-Fi: {ssid})."
            return {"ok": True, "network": info}, ActionResult(
                type="network_info", target=ssid, status="executed", detail=detail
            )
        detail = f"Could not read network info: {completed.stderr.strip()}"
        return {"ok": False, "error": detail}, ActionResult(
            type="network_info", target="Network", status="failed", detail=detail
        )

    def manage_notes(
        self, action: str = "list", title: str = "", content: str = "", id_or_title: str = ""
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.productivity is None:
            detail = "Productivity store is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="notes", target="Notes", status="failed", detail=detail
            )
        act = action.strip().lower()
        if act == "add":
            note = self.productivity.add_note(title=title, content=content)
            detail = f"Saved note '{note['title']}' (ID: {note['id']})."
            return {"ok": True, "note": note}, ActionResult(
                type="notes", target=note["title"], status="executed", detail=detail
            )
        if act == "delete":
            removed = self.productivity.delete_note(id_or_title or title)
            detail = f"Deleted {removed} note(s)."
            return {"ok": removed > 0, "removed": removed}, ActionResult(
                type="notes", target=id_or_title or title, status="executed" if removed else "failed", detail=detail
            )
        notes = self.productivity.list_notes()
        detail = f"Loaded {len(notes)} note(s)."
        return {"ok": True, "notes": notes}, ActionResult(
            type="notes", target="Notes", status="executed", detail=detail
        )

    def manage_todos(
        self, action: str = "list", task: str = "", due: str = "", id_or_task: str = ""
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.productivity is None:
            detail = "Productivity store is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="todos", target="To-Do", status="failed", detail=detail
            )
        act = action.strip().lower()
        if act == "add":
            item = self.productivity.add_todo(task=task, due=due)
            detail = f"Added task '{item['task']}' (ID: {item['id']})."
            return {"ok": True, "todo": item}, ActionResult(
                type="todos", target=item["task"], status="executed", detail=detail
            )
        if act in {"complete", "done"}:
            item = self.productivity.toggle_todo(id_or_task or task, done=True)
            if item:
                detail = f"Marked '{item['task']}' as done."
                return {"ok": True, "todo": item}, ActionResult(
                    type="todos", target=item["task"], status="executed", detail=detail
                )
            detail = f"Task '{id_or_task or task}' not found."
            return {"ok": False, "error": detail}, ActionResult(
                type="todos", target=id_or_task or task, status="failed", detail=detail
            )
        if act == "delete":
            removed = self.productivity.delete_todo(id_or_task or task)
            detail = f"Deleted {removed} task(s)."
            return {"ok": removed > 0, "removed": removed}, ActionResult(
                type="todos", target=id_or_task or task, status="executed" if removed else "failed", detail=detail
            )
        todos = self.productivity.list_todos()
        detail = f"Loaded {len(todos)} task(s)."
        return {"ok": True, "todos": todos}, ActionResult(
            type="todos", target="To-Do", status="executed", detail=detail
        )

    def manage_automations(
        self,
        action: str = "list",
        name: str = "",
        prompt: str = "",
        schedule_type: str = "interval_minutes",
        interval_minutes: int = 60,
        daily_time: str = "08:00",
        id_or_name: str = "",
        execute: bool = True,
    ) -> tuple[dict[str, Any], ActionResult]:
        if self.automations is None:
            detail = "Automation engine is not initialized."
            return {"ok": False, "error": detail}, ActionResult(
                type="automation", target="Automations", status="failed", detail=detail
            )
        act = action.strip().lower()
        if act == "create":
            rule = self.automations.add_rule(
                name=name or prompt[:40],
                prompt=prompt,
                schedule_type=schedule_type,
                interval_minutes=interval_minutes,
                daily_time=daily_time,
            )
            detail = f"Created automation '{rule['name']}' (ID: {rule['id']}, next: {rule['next_run_at']})."
            return {"ok": True, "rule": rule}, ActionResult(
                type="automation", target=rule["name"], status="executed", detail=detail
            )
        if act in {"pause", "enable", "toggle"}:
            state = None if act == "toggle" else (act == "enable")
            rule = self.automations.toggle_rule(id_or_name or name, enabled=state)
            if rule is None:
                detail = f"Automation '{id_or_name or name}' not found."
                return {"ok": False, "error": detail}, ActionResult(
                    type="automation", target=id_or_name or name, status="failed", detail=detail
                )
            detail = f"Automation '{rule['name']}' is now {'enabled' if rule['enabled'] else 'paused'}."
            return {"ok": True, "rule": rule}, ActionResult(
                type="automation", target=rule["name"], status="executed", detail=detail
            )
        if act == "delete":
            removed = self.automations.delete_rule(id_or_name or name)
            if removed is None:
                detail = f"Automation '{id_or_name or name}' not found."
                return {"ok": False, "error": detail}, ActionResult(
                    type="automation", target=id_or_name or name, status="failed", detail=detail
                )
            detail = f"Deleted automation '{removed['name']}'."
            return {"ok": True, "deleted": removed}, ActionResult(
                type="automation", target=removed["name"], status="executed", detail=detail
            )
        if act == "run_now":
            if not execute or not self.automation_enabled:
                return self._planned("automation", id_or_name or name, f"Prepared running automation '{id_or_name or name}'.")
            updated = self.automations.run_now(id_or_name or name)
            if updated is None:
                detail = f"Automation '{id_or_name or name}' not found."
                return {"ok": False, "error": detail}, ActionResult(
                    type="automation", target=id_or_name or name, status="failed", detail=detail
                )
            detail = f"Ran '{updated['name']}' ({updated['last_status']}): {updated['last_reply'][:120]}"
            return {"ok": updated["last_status"] == "ok", "rule": updated}, ActionResult(
                type="automation", target=updated["name"], status="executed", detail=detail
            )
        rules = self.automations.list_rules()
        detail = f"Loaded {len(rules)} automation rule(s)."
        return {"ok": True, "automations": rules}, ActionResult(
            type="automation", target="Automations", status="executed", detail=detail
        )

    def get_full_telemetry(self, force: bool = False) -> dict[str, Any]:
        return get_full_telemetry(force=force)

    def list_processes(self, sort_by: str = "memory", limit: int = 15) -> tuple[dict[str, Any], ActionResult]:
        return list_processes(sort_by=sort_by, limit=limit)

    def open_windows_setting(self, section: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        return open_windows_setting(section=section, execute=execute and self.automation_enabled)

    def wifi_control(self, action: str = "list", ssid: str = "", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        return wifi_control(action=action, ssid=ssid, execute=execute and self.automation_enabled)

    def mouse_control(
        self,
        action: str = "click",
        x: int | None = None,
        y: int | None = None,
        delta: int = -240,
        execute: bool = True,
    ) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("ui_input_control"):
            detail = "UI/Mouse input permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="mouse", target=action, status="skipped", detail=detail
            )
        return mouse_control(action=action, x=x, y=y, delta=delta, execute=execute and self.automation_enabled)

    def click_ui_element(
        self, window_title: str, element_name: str, execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        return click_ui_element(
            window_title=window_title,
            element_name=element_name,
            execute=execute and self.automation_enabled,
        )

    def winget_packages(
        self, action: str = "search", query: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        return winget_packages(action=action, query=query, execute=execute and self.automation_enabled)

    def empty_recycle_bin(self, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        return empty_recycle_bin(execute=execute and self.automation_enabled)

    def inspect_ui_elements(self, window_title: str, limit: int = 35) -> tuple[dict[str, Any], ActionResult]:
        return inspect_ui_elements(window_title=window_title, limit=limit)

    def manage_services(
        self, action: str = "list", service_name: str = "", filter_text: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("process_service_control") and action.strip().lower() != "list":
            detail = "Service control permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="service_control", target=service_name or action, status="skipped", detail=detail
            )
        return manage_services(
            action=action,
            service_name=service_name,
            filter_text=filter_text,
            execute=execute and self.automation_enabled,
        )

    def manage_devices(
        self, action: str = "list", category: str = "all", device_name: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("system_hardware_control") and action.strip().lower() != "list":
            detail = "Hardware/Device control permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="device_control", target=device_name or category, status="skipped", detail=detail
            )
        return manage_devices(
            action=action,
            category=category,
            device_name=device_name,
            execute=execute and self.automation_enabled,
        )

    def registry_control(
        self,
        action: str = "read",
        key_path: str = "",
        value_name: str = "",
        value_data: str = "",
        value_type: str = "REG_SZ",
        execute: bool = True,
    ) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("system_hardware_control") and action.strip().lower() != "read":
            detail = "Registry write permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="registry", target=key_path, status="skipped", detail=detail
            )
        return registry_control(
            action=action,
            key_path=key_path,
            value_name=value_name,
            value_data=value_data,
            value_type=value_type,
            execute=execute and self.automation_enabled,
        )

    def manage_startup_and_env(
        self, action: str = "list_startup", name: str = "", value: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        return manage_startup_and_env(
            action=action,
            name=name,
            value=value,
            execute=execute and self.automation_enabled,
        )

    def archive_files(
        self, action: str, source: str, destination: str, execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("all_drives_access"):
            detail = "Drive & archive write permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="archive", target=source, status="skipped", detail=detail
            )
        return archive_files(
            action=action,
            source_path=resolve_user_path(source),
            destination_path=resolve_user_path(destination),
            execute=execute and self.automation_enabled,
        )

    def path_info_or_rename(
        self, action: str, path: str, new_name: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        return path_info_or_rename(
            action=action,
            target_path=resolve_user_path(path),
            new_name=new_name,
            execute=execute and self.automation_enabled,
        )

    def run_elevated_powershell(
        self, command: str, reason: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("allow_admin_elevation") or not self._has_permission("shell_access"):
            detail = "Admin elevation or shell permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="admin_shell", target=reason or "Admin PowerShell", status="skipped", detail=detail
            )
        lowered = command.lower()
        for pattern in _DESTRUCTIVE_PS_PATTERNS:
            if re.search(pattern, lowered):
                detail = "Blocked potentially destructive system command."
                return {"ok": False, "error": detail}, ActionResult(
                    type="admin_shell", target=reason or "Admin PowerShell", status="skipped", detail=detail
                )
        return run_elevated_powershell(
            command=command,
            reason=reason,
            execute=execute and self.automation_enabled,
        )

    def calculate_expression(self, expression: str) -> tuple[dict[str, Any], ActionResult]:
        return calculate_expression(expression)

    def window_layout_control(
        self, action: str, title_query: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("ui_input_control"):
            detail = "UI/Window layout permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="window_layout", target=action, status="skipped", detail=detail
            )
        return window_layout_control(action=action, title_query=title_query, execute=execute and self.automation_enabled)

    def toggle_dark_mode(self, mode: str = "toggle", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("system_hardware_control"):
            detail = "System/Registry theme permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="theme", target=mode, status="skipped", detail=detail
            )
        return toggle_dark_mode(mode=mode, execute=execute and self.automation_enabled)

    def power_plan_control(self, plan: str = "list", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        return power_plan_control(plan=plan, execute=execute and self.automation_enabled)

    def network_diagnostics(
        self, action: str = "ping", target: str = "8.8.8.8", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        return network_diagnostics(action=action, target=target, execute=execute and self.automation_enabled)

    def cleanup_temp_files(self, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("all_drives_access"):
            detail = "Filesystem permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="temp_cleanup", target="TEMP", status="skipped", detail=detail
            )
        return cleanup_temp_files(execute=execute and self.automation_enabled)

    def generate_password_or_pin(
        self, length: int = 16, copy_to_clipboard: bool = True, only_digits: bool = False, execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        return generate_password_or_pin(
            length=length,
            copy_to_clipboard=copy_to_clipboard,
            only_digits=only_digits,
            execute=execute and self.automation_enabled,
        )

    def notify_and_speak(
        self, title: str = "JARVIS", message: str = "", speak: bool = False, execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        return notify_and_speak(
            title=title,
            message=message,
            speak=speak,
            execute=execute and self.automation_enabled,
        )

    def open_path(self, path: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        target = resolve_user_path(path)
        if not target.exists():
            detail = f"Path does not exist: {target}"
            return {"ok": False, "error": detail}, ActionResult(
                type="open_path", target=str(target), status="failed", detail=detail
            )
        if not execute or not self.automation_enabled:
            return self._planned("open_path", str(target), f"Prepared opening {target}")
        if hasattr(os, "startfile"):
            os.startfile(str(target))
            detail = f"Opened {target}."
            return {"ok": True, "path": str(target), "detail": detail}, ActionResult(
                type="open_path", target=str(target), status="executed", detail=detail
            )
        detail = "Opening local files/folders via startfile is only supported on Windows."
        return {"ok": False, "error": detail}, ActionResult(
            type="open_path", target=str(target), status="failed", detail=detail
        )

    def move_or_copy_path(
        self, source: str, destination: str, move: bool = True, execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        src = resolve_user_path(source)
        dst = resolve_user_path(destination)
        if not src.exists():
            detail = f"Source not found: {src}"
            return {"ok": False, "error": detail}, ActionResult(
                type="file_transfer", target=str(src), status="failed", detail=detail
            )
        if _is_protected_system_path(src) or _is_protected_system_path(dst):
            detail = "Refusing to modify protected Windows system directories."
            return {"ok": False, "error": detail}, ActionResult(
                type="file_transfer", target=str(src), status="skipped", detail=detail
            )
        verb = "Move" if move else "Copy"
        if not execute or not self.automation_enabled:
            return self._planned("file_transfer", str(dst), f"Prepared {verb.lower()} {src} -> {dst}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if move:
            final_dst = shutil.move(str(src), str(dst))
        elif src.is_dir():
            final_dst = shutil.copytree(str(src), str(dst), dirs_exist_ok=True)
        else:
            final_dst = shutil.copy2(str(src), str(dst))
        detail = f"{verb}d {src.name} to {final_dst}."
        return {"ok": True, "destination": str(final_dst), "detail": detail}, ActionResult(
            type="file_transfer", target=str(final_dst), status="executed", detail=detail
        )

    def delete_to_recycle_bin(self, path: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        target = resolve_user_path(path)
        if not target.exists():
            detail = f"Path not found: {target}"
            return {"ok": False, "error": detail}, ActionResult(
                type="delete_file", target=str(target), status="failed", detail=detail
            )
        if _is_protected_system_path(target):
            detail = f"Refusing to delete protected system path: {target}"
            return {"ok": False, "error": detail}, ActionResult(
                type="delete_file", target=str(target), status="skipped", detail=detail
            )
        if not execute or not self.automation_enabled:
            return self._planned("delete_file", str(target), f"Prepared moving {target} to Recycle Bin")
        escaped = str(target).replace("'", "''")
        ps_cmd = (
            "Add-Type -AssemblyName Microsoft.VisualBasic; "
            f"if (Test-Path -LiteralPath '{escaped}' -PathType Container) {{ "
            f"[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory('{escaped}', 'OnlyErrorDialogs', 'SendToRecycleBin') "
            "} else { "
            f"[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile('{escaped}', 'OnlyErrorDialogs', 'SendToRecycleBin') "
            "}"
        )
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        ok = completed.returncode == 0 and not target.exists()
        detail = f"Moved {target.name} to Recycle Bin." if ok else f"Delete failed: {completed.stderr.strip()}"
        return {"ok": ok, "detail": detail}, ActionResult(
            type="delete_file", target=str(target), status="executed" if ok else "failed", detail=detail
        )

    def list_open_windows(self) -> tuple[dict[str, Any], ActionResult]:
        ps_cmd = (
            "Get-Process | Where-Object { $_.MainWindowTitle -ne '' } | "
            "Select-Object ProcessName, MainWindowTitle | ConvertTo-Json -Compress"
        )
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        windows: list[dict[str, str]] = []
        if completed.returncode == 0 and completed.stdout.strip():
            raw = json.loads(completed.stdout)
            if isinstance(raw, dict):
                raw = [raw]
            windows = [
                {"process": str(item.get("ProcessName", "")), "title": str(item.get("MainWindowTitle", ""))}
                for item in raw
            ]
        detail = f"Found {len(windows)} open window(s)."
        return {"ok": True, "windows": windows}, ActionResult(
            type="list_windows", target="Open Windows", status="executed", detail=detail
        )

    def focus_window(self, title_query: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        if not execute or not self.automation_enabled:
            return self._planned("focus_window", title_query, f"Prepared focusing window '{title_query}'")
        safe_title = title_query.replace("'", "''")
        ps_cmd = f"$ws = New-Object -ComObject WScript.Shell; if ($ws.AppActivate('{safe_title}')) {{ Write-Output 'FOCUSED' }}"
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        ok = "FOCUSED" in completed.stdout
        detail = f"Focused '{title_query}'." if ok else f"Could not find open window matching '{title_query}'."
        return {"ok": ok, "detail": detail}, ActionResult(
            type="focus_window", target=title_query, status="executed" if ok else "failed", detail=detail
        )

    def type_or_hotkey(
        self, text: str = "", hotkey: str = "", press_enter: bool = False, execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if not execute or not self.automation_enabled:
            return self._planned("keyboard", hotkey or "text", f"Prepared keyboard action: {hotkey or text[:40]}")
        text_b64 = base64.b64encode(text.encode("utf-8")).decode("ascii") if text else ""
        safe_hotkey = hotkey.replace("'", "''")
        enter_part = "Start-Sleep -Milliseconds 120; $ws.SendKeys('{ENTER}');" if press_enter else ""
        ps_cmd = f"""
Add-Type -AssemblyName System.Windows.Forms
$ws = New-Object -ComObject WScript.Shell
if ('{text_b64}' -ne '') {{
    $t = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{text_b64}'))
    [System.Windows.Forms.Clipboard]::SetText($t, [System.Windows.Forms.TextDataFormat]::UnicodeText)
    Start-Sleep -Milliseconds 100
    $ws.SendKeys('^v')
}}
if ('{safe_hotkey}' -ne '') {{
    Start-Sleep -Milliseconds 100
    $ws.SendKeys('{safe_hotkey}')
}}
{enter_part}
Write-Output 'OK'
"""
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        ok = "OK" in completed.stdout
        detail = "Executed keyboard input." if ok else f"Keyboard action failed: {completed.stderr.strip()}"
        return {"ok": ok, "detail": detail}, ActionResult(
            type="keyboard", target=hotkey or "Text Input", status="executed" if ok else "failed", detail=detail
        )

    def clipboard_action(
        self, action: str = "get", text: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        act = action.strip().lower()
        if act == "set":
            if not execute or not self.automation_enabled:
                return self._planned("clipboard", "Set Clipboard", f"Prepared setting clipboard text ({len(text)} chars)")
            b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
            ps_cmd = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                f"$t=[System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}')); "
                "[System.Windows.Forms.Clipboard]::SetText($t, [System.Windows.Forms.TextDataFormat]::UnicodeText)"
            )
            completed = subprocess.run(
                ["powershell", "-NoProfile", "-STA", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            ok = completed.returncode == 0
            detail = "Updated clipboard text." if ok else f"Clipboard write failed: {completed.stderr.strip()}"
            return {"ok": ok, "detail": detail}, ActionResult(
                type="clipboard", target="Set Clipboard", status="executed" if ok else "failed", detail=detail
            )

        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "if ([System.Windows.Forms.Clipboard]::ContainsText()) { [System.Windows.Forms.Clipboard]::GetText() }"
        )
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        clip_text = completed.stdout.strip()[:4000]
        detail = f"Read {len(clip_text)} character(s) from clipboard."
        return {"ok": True, "text": clip_text}, ActionResult(
            type="clipboard", target="Read Clipboard", status="executed", detail=detail
        )

    def set_brightness(self, level: int, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        clamped = max(0, min(100, int(level)))
        if not execute or not self.automation_enabled:
            return self._planned("brightness", f"{clamped}%", f"Prepared setting screen brightness to {clamped}%")
        ps_cmd = f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {clamped})"
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        ok = completed.returncode == 0
        detail = f"Set screen brightness to {clamped}%." if ok else f"Could not adjust brightness: {completed.stderr.strip()}"
        return {"ok": ok, "level": clamped, "detail": detail}, ActionResult(
            type="brightness", target=f"{clamped}%", status="executed" if ok else "failed", detail=detail
        )

    def power_control(self, action: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        act = action.strip().lower()
        commands = {
            "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
            "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            "restart": ["shutdown", "/r", "/t", "5"],
            "shutdown": ["shutdown", "/s", "/t", "5"],
        }
        if act not in commands:
            detail = f"Unsupported power action '{action}'."
            return {"ok": False, "error": detail}, ActionResult(
                type="power_control", target=action, status="failed", detail=detail
            )
        if not execute or not self.automation_enabled:
            return self._planned("power_control", act, f"Prepared PC power action: {act}")
        subprocess.Popen(commands[act])
        detail = f"Executed power action: {act}."
        return {"ok": True, "detail": detail}, ActionResult(
            type="power_control", target=act, status="executed", detail=detail
        )

    def run_powershell(
        self, command: str, reason: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        if not self._has_permission("shell_access"):
            detail = "Shell/PowerShell permission is disabled in Settings."
            return {"ok": False, "error": detail}, ActionResult(
                type="powershell", target=reason or "PowerShell", status="skipped", detail=detail
            )
        lowered = command.lower()
        for pattern in _DESTRUCTIVE_PS_PATTERNS:
            if re.search(pattern, lowered):
                detail = "Blocked potentially destructive system command."
                return {"ok": False, "error": detail}, ActionResult(
                    type="powershell", target=reason or "PowerShell", status="skipped", detail=detail
                )

        if not execute or not self.automation_enabled:
            return self._planned("powershell", reason or "PowerShell", f"Prepared command: {command}")

        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        stdout = completed.stdout.strip()[:6000]
        stderr = completed.stderr.strip()[:1500]
        ok = completed.returncode == 0
        detail = reason or (stdout[:120] if stdout else f"Exit code {completed.returncode}")
        return {
            "ok": ok,
            "returncode": completed.returncode,
            "stdout": stdout,
            "stderr": stderr,
        }, ActionResult(
            type="powershell",
            target=reason or "PowerShell",
            status="executed" if ok else "failed",
            detail=detail,
        )
