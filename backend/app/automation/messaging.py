"""Contacts management and automated message sending (WhatsApp by name or number, plus Email)."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import threading
import uuid
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.models.schemas import ActionResult


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_phone(raw_phone: str) -> str:
    """Keep digits (and optional leading '+') for phone numbers."""
    cleaned = re.sub(r"[^\d+]", "", raw_phone.strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    return cleaned


def _digits_only(phone: str) -> str:
    return re.sub(r"\D", "", phone)


def _ps_b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class ContactStore:
    """JSON-backed contact directory for JARVIS messaging."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "contacts.json"
        self._lock = threading.Lock()
        self._contacts: list[dict[str, str]] = self._load()

    def _load(self) -> list[dict[str, str]]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._contacts, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def save_contact(self, name: str, phone: str = "", email: str = "") -> dict[str, str]:
        cleaned_name = name.strip()
        norm_phone = normalize_phone(phone) if phone.strip() else ""
        cleaned_email = email.strip()
        with self._lock:
            for existing in self._contacts:
                if existing["name"].lower() == cleaned_name.lower():
                    if norm_phone:
                        existing["phone"] = norm_phone
                    if cleaned_email:
                        existing["email"] = cleaned_email
                    self._save()
                    return dict(existing)

            entry = {
                "name": cleaned_name,
                "phone": norm_phone,
                "email": cleaned_email,
            }
            self._contacts.append(entry)
            self._save()
            return dict(entry)

    def find_contact(self, query: str) -> dict[str, str] | None:
        needle = query.strip().lower()
        if not needle:
            return None
        with self._lock:
            for item in self._contacts:
                if item["name"].lower() == needle:
                    return dict(item)
            for item in self._contacts:
                if needle in item["name"].lower():
                    return dict(item)
        return None

    def list_contacts(self) -> list[dict[str, str]]:
        with self._lock:
            return [dict(item) for item in sorted(self._contacts, key=lambda c: c["name"].lower())]

    def edit_contact(
        self,
        current_name: str,
        new_name: str = "",
        new_phone: str = "",
        new_email: str = "",
    ) -> dict[str, str] | None:
        """Update an existing contact's name, phone number, or email."""
        needle = current_name.strip().lower()
        if not needle:
            return None
        with self._lock:
            target = None
            for item in self._contacts:
                if item["name"].lower() == needle:
                    target = item
                    break
            if target is None:
                for item in self._contacts:
                    if needle in item["name"].lower():
                        target = item
                        break
            if target is None:
                return None
            if new_name.strip():
                target["name"] = new_name.strip()
            if new_phone is not None and new_phone.strip():
                target["phone"] = normalize_phone(new_phone)
            elif new_phone == "":
                pass
            if new_email is not None and new_email.strip():
                target["email"] = new_email.strip()
            self._save()
            return dict(target)

    def delete_contact(self, name_or_phone: str) -> dict[str, str] | None:
        """Delete a saved contact by name or phone number."""
        needle = name_or_phone.strip().lower()
        needle_digits = _digits_only(name_or_phone)
        if not needle:
            return None
        with self._lock:
            idx = None
            for i, item in enumerate(self._contacts):
                if item["name"].lower() == needle or (
                    needle_digits and _digits_only(item.get("phone", "")) == needle_digits
                ):
                    idx = i
                    break
            if idx is None:
                for i, item in enumerate(self._contacts):
                    if needle in item["name"].lower():
                        idx = i
                        break
            if idx is None:
                return None
            removed = self._contacts.pop(idx)
            self._save()
            return dict(removed)


_WHATSAPP_MENU_PATTERNS: dict[str, tuple[str, str]] = {
    "clear_chat": ("Clear chat|Clear messages", "^Clear( chat| messages)?$"),
    "delete_chat": ("Delete chat", "^Delete( chat)?$"),
    "mute_chat": ("Mute notifications|Unmute notifications", "^Mute( notifications)?$"),
    "pin_chat": ("Pin chat|Unpin chat", ""),
    "archive_chat": ("Archive chat|Unarchive chat", ""),
    "mark_unread": ("Mark as unread|Mark as read", ""),
    "block_contact": ("^Block", "^Block$"),
    "close_chat": ("Close chat", ""),
}

_WHATSAPP_SECTION_NAMES: dict[str, str] = {
    "chats": "Chats",
    "calls": "Calls",
    "status": "Status",
    "channels": "Channels",
    "communities": "Communities",
    "archived": "Archived",
    "all": "All",
    "unread": "Unread",
    "favourites": "Favourites",
    "favorites": "Favourites",
    "meta_ai": "Meta AI",
    "new_chat": "New chat",
}


def _whatsapp_uia_header(type_suffix: str) -> str:
    """Shared PowerShell Win32 + UIAutomation preamble targeting WhatsApp WebView2."""
    return f"""
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Windows.Forms,UIAutomationClient,UIAutomationTypes
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class JarvisWin32_{type_suffix} {{
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, uint dwData, UIntPtr dwExtraInfo);
    [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);

    public static bool ForceForeground(IntPtr target) {{
        if (target == IntPtr.Zero) return false;
        IntPtr fg = GetForegroundWindow();
        uint pid;
        uint fgThread = fg != IntPtr.Zero ? GetWindowThreadProcessId(fg, out pid) : 0;
        uint curThread = GetCurrentThreadId();
        keybd_event(0x12, 0, 0, UIntPtr.Zero);
        keybd_event(0x12, 0, 2, UIntPtr.Zero);
        if (fgThread != 0 && fgThread != curThread) AttachThreadInput(curThread, fgThread, true);
        ShowWindow(target, 9);
        BringWindowToTop(target);
        bool ok = SetForegroundWindow(target);
        if (fgThread != 0 && fgThread != curThread) AttachThreadInput(curThread, fgThread, false);
        return ok;
    }}

    public static void ClickAt(int x, int y) {{
        SetCursorPos(x, y);
        System.Threading.Thread.Sleep(60);
        mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero);
        mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
    }}

    public static void RightClickAt(int x, int y) {{
        SetCursorPos(x, y);
        System.Threading.Thread.Sleep(60);
        mouse_event(0x0008, 0, 0, 0, UIntPtr.Zero);
        mouse_event(0x0010, 0, 0, 0, UIntPtr.Zero);
    }}

    public static void SendCtrlKey(byte vk) {{
        keybd_event(0x11, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(35);
        keybd_event(vk, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(35);
        keybd_event(vk, 0, 2, UIntPtr.Zero);
        System.Threading.Thread.Sleep(35);
        keybd_event(0x11, 0, 2, UIntPtr.Zero);
    }}

    public static void SendEnter() {{
        keybd_event(0x0D, 0, 0, UIntPtr.Zero);
        System.Threading.Thread.Sleep(35);
        keybd_event(0x0D, 0, 2, UIntPtr.Zero);
    }}
}}
"@
$ws = New-Object -ComObject WScript.Shell
$waWeb = $null
$waHost = $null
for ($i = 0; $i -lt 20; $i++) {{
    $wins = [System.Windows.Automation.AutomationElement]::RootElement.FindAll(
        [System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition
    )
    foreach ($w in $wins) {{
        if ($w.Current.Name -like '*WhatsApp*') {{
            if ($w.Current.ClassName -eq 'Chrome_WidgetWin_1') {{ $waWeb = $w }}
            elseif ($w.Current.ClassName -eq 'WinUIDesktopWin32WindowClass') {{ $waHost = $w }}
        }}
    }}
    if ($waWeb -ne $null) {{ break }}
    Start-Sleep -Milliseconds 400
}}
if ($waWeb -eq $null) {{ Write-Output 'WHATSAPP_NOT_FOUND'; exit 1 }}

function Focus-WhatsApp {{
    if ($waHost -ne $null) {{
        $hh = [IntPtr]$waHost.Current.NativeWindowHandle
        if ($hh -ne [IntPtr]::Zero) {{ [JarvisWin32_{type_suffix}]::ForceForeground($hh) | Out-Null }}
    }}
    $hw = [IntPtr]$waWeb.Current.NativeWindowHandle
    if ($hw -ne [IntPtr]::Zero) {{ [JarvisWin32_{type_suffix}]::ForceForeground($hw) | Out-Null }}
    Start-Sleep -Milliseconds 250
}}
Focus-WhatsApp
Start-Sleep -Milliseconds 350

function Click-El($el) {{
    $r = $el.Current.BoundingRectangle
    if ($r.Width -gt 0 -and $r.Height -gt 0) {{
        [JarvisWin32_{type_suffix}]::ClickAt([int]($r.Left + $r.Width / 2), [int]($r.Top + $r.Height / 2))
        return $true
    }}
    return $false
}}

$dataItemCond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::DataItem
)
$editCond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit
)
$btnCond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button
)

function Find-Composer {{
    $edits = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $editCond)
    foreach ($ed in $edits) {{
        if ($ed.Current.Name -match 'Type a message') {{ return $ed }}
    }}
    return $null
}}

function Find-Row($q1, $q2) {{
    $rows = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $dataItemCond)
    $p = ($q1 -replace '\\\\s+', '').ToLower()
    $f = ($q2 -replace '\\\\s+', '').ToLower()
    foreach ($row in $rows) {{
        $r = $row.Current.BoundingRectangle
        $rn = $row.Current.Name
        if ($r.Left -ge 100 -and $r.Left -le 580 -and $r.Top -ge 180 -and $rn -and $rn -ne 'Pinned chat') {{
            $rns = ($rn -replace '\\\\s+', '').ToLower()
            if (($p -ne '' -and $rns -like "*$p*") -or ($f -ne '' -and $rn.ToLower() -match ("\\\\b" + [regex]::Escape($f) + "\\\\b"))) {{
                return $row
            }}
        }}
    }}
    return $null
}}

function Composer-Matches($comp, $q1, $q2) {{
    if ($comp -eq $null) {{ return $false }}
    $cname = ($comp.Current.Name -replace '\\\\s+', '').ToLower()
    $p = ($q1 -replace '\\\\s+', '').ToLower()
    $f = ($q2 -replace '\\\\s+', '').ToLower()
    if ($p -ne '' -and $cname -like "*$p*") {{ return $true }}
    if ($f -ne '' -and $cname -like "*$f*") {{ return $true }}
    return $false
}}

function Open-ContactRow($q1, $q2) {{
    $curComp = Find-Composer
    if (Composer-Matches $curComp $q1 $q2) {{ return $true }}

    $row = Find-Row $q1 $q2
    if ($row -eq $null) {{
        Focus-WhatsApp
        $edits = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $editCond)
        foreach ($ed in $edits) {{
            if ($ed.Current.Name -match 'Search') {{ Click-El $ed | Out-Null; break }}
        }}
        Start-Sleep -Milliseconds 300
        [JarvisWin32_{type_suffix}]::SendCtrlKey(0x41)
        Start-Sleep -Milliseconds 120
        $term = if ($q2 -ne '') {{ $q2 }} else {{ $q1 }}
        [System.Windows.Forms.Clipboard]::SetText($term, [System.Windows.Forms.TextDataFormat]::UnicodeText)
        Start-Sleep -Milliseconds 120
        [JarvisWin32_{type_suffix}]::SendCtrlKey(0x56)
        Start-Sleep -Milliseconds 1200
        $row = Find-Row $q1 $q2
    }}
    if ($row -eq $null) {{ return $false }}
    Focus-WhatsApp
    Click-El $row | Out-Null
    Start-Sleep -Milliseconds 700
    $newComp = Find-Composer
    return (Composer-Matches $newComp $q1 $q2)
}}
"""


class MessagingService:
    """Sends messages directly by contact name or phone/email, or stages drafts when confirmation is enabled."""

    def __init__(self, data_dir: Path, automation_enabled: bool = True) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.automation_enabled = automation_enabled
        self.contacts = ContactStore(self.data_dir)
        self.drafts_path = self.data_dir / "pending_messages.json"
        self._lock = threading.Lock()
        self._drafts: list[dict[str, Any]] = self._load_drafts()

    def _load_drafts(self) -> list[dict[str, Any]]:
        if not self.drafts_path.exists():
            return []
        try:
            data = json.loads(self.drafts_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save_drafts(self) -> None:
        tmp = self.drafts_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._drafts, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.drafts_path)

    def list_drafts(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items = [dict(d) for d in self._drafts if status is None or d.get("status") == status]
        items.sort(key=lambda d: d.get("created_at", ""), reverse=True)
        return items

    def _get_draft(self, draft_id: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            if draft_id:
                for d in self._drafts:
                    if d["id"] == draft_id:
                        return dict(d)
                return None
            for d in reversed(self._drafts):
                if d.get("status") == "pending_confirmation":
                    return dict(d)
        return None

    def _resolve_recipient(
        self, recipient: str, channel: str, contact_target: str = ""
    ) -> tuple[str, str, str, str | None]:
        """Return (display_name, address, resolution_mode, error_message)."""
        raw_target = contact_target.strip() or recipient.strip()

        if channel == "email":
            if "@" in raw_target:
                return recipient.strip(), raw_target, "email", None
            contact = self.contacts.find_contact(recipient)
            if contact and contact.get("email"):
                return contact["name"], contact["email"], "email", None
            return recipient, "", "email", f"No email address found for '{recipient}'."

        digits = _digits_only(raw_target)
        if len(digits) >= 8 and not re.search(r"[a-zA-Z]", raw_target):
            return recipient.strip(), normalize_phone(raw_target), "phone", None

        contact = self.contacts.find_contact(recipient)
        if contact and contact.get("phone"):
            return contact["name"], contact["phone"], "phone", None

        return recipient.strip(), recipient.strip(), "whatsapp_name", None

    @staticmethod
    def _build_preview_url(channel: str, mode: str, target_addr: str, text: str, subject: str) -> str | None:
        if channel == "email":
            return f"mailto:{quote(target_addr)}?subject={quote(subject or 'Message from JARVIS')}&body={quote(text)}"
        if mode == "phone":
            digits = _digits_only(target_addr)
            return f"https://wa.me/{digits}?text={quote(text)}"
        return None

    def prepare_message(
        self,
        recipient: str,
        message: str,
        channel: str = "whatsapp",
        subject: str = "",
        contact_target: str = "",
    ) -> tuple[dict[str, Any], ActionResult]:
        """Create a pending message draft awaiting confirmation."""
        chan = channel.strip().lower()
        if chan not in {"whatsapp", "email"}:
            chan = "whatsapp"

        if not message.strip():
            detail = f"Message text is empty. Ask what to send to {recipient}."
            return {"ok": False, "needs_message_text": True, "error": detail}, ActionResult(
                type="message_draft", target=recipient, status="failed", detail=detail
            )

        display_name, target_addr, mode, err = self._resolve_recipient(recipient, chan, contact_target)
        if err:
            return {"ok": False, "needs_contact_info": True, "error": err}, ActionResult(
                type="message_draft", target=recipient, status="failed", detail=err
            )

        draft_id = f"msg-{uuid.uuid4().hex[:6]}"
        preview_url = self._build_preview_url(chan, mode, target_addr, message.strip(), subject.strip())
        draft = {
            "id": draft_id,
            "channel": chan,
            "mode": mode,
            "recipient_name": display_name,
            "recipient_target": target_addr,
            "subject": subject.strip(),
            "message": message.strip(),
            "status": "pending_confirmation",
            "created_at": _utc_now_iso(),
            "url": preview_url,
        }
        with self._lock:
            self._drafts.append(draft)
            self._save_drafts()

        detail = f"Draft {draft_id} to {display_name}: \"{message.strip()}\" — waiting for confirmation."
        return {"ok": True, "draft": draft}, ActionResult(
            type="message_draft",
            target=f"{chan.title()}: {display_name}",
            status="planned",
            detail=detail,
            url=preview_url,
            draft_id=draft_id,
        )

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
        """Send a message immediately to a contact name, phone number, or email."""
        chan = channel.strip().lower()
        if chan not in {"whatsapp", "email"}:
            chan = "whatsapp"

        if not recipient.strip():
            detail = "Recipient name or number is required."
            return {"ok": False, "needs_recipient": True, "error": detail}, ActionResult(
                type="send_message", target="Message", status="failed", detail=detail
            )
        if not message.strip():
            detail = f"Message text is empty. Ask what to send to {recipient}."
            return {"ok": False, "needs_message_text": True, "error": detail}, ActionResult(
                type="send_message", target=recipient, status="failed", detail=detail
            )

        display_name, target_addr, mode, err = self._resolve_recipient(recipient, chan, contact_target)
        if err:
            return {"ok": False, "needs_contact_info": True, "error": err}, ActionResult(
                type="send_message", target=recipient, status="failed", detail=err
            )

        preview_url = self._build_preview_url(chan, mode, target_addr, message.strip(), subject.strip())
        record_id = f"msg-{uuid.uuid4().hex[:6]}"
        record = {
            "id": record_id,
            "channel": chan,
            "mode": mode,
            "recipient_name": display_name,
            "recipient_target": target_addr,
            "subject": subject.strip(),
            "message": message.strip(),
            "status": "planned" if (not execute or not self.automation_enabled) else "sending",
            "created_at": _utc_now_iso(),
            "url": preview_url,
        }

        if not execute or not self.automation_enabled:
            with self._lock:
                self._drafts.append(record)
                self._save_drafts()
            detail = f"Prepared {chan} message to {display_name}: \"{message.strip()}\"."
            return {"ok": True, "status": "planned", "draft": record}, ActionResult(
                type="send_message",
                target=f"{chan.title()}: {display_name}",
                status="planned",
                detail=detail,
                url=preview_url,
            )

        ok, detail = self._execute_dispatch(
            channel=chan,
            mode=mode,
            target_addr=target_addr,
            subject=subject.strip(),
            text=message.strip(),
            auto_submit=auto_submit,
        )
        record["status"] = "sent" if ok else "failed"
        record["sent_at"] = _utc_now_iso()
        record["detail"] = detail
        with self._lock:
            self._drafts.append(record)
            self._save_drafts()

        return {"ok": ok, "detail": detail, "message_id": record_id}, ActionResult(
            type="send_message",
            target=f"{chan.title()}: {display_name}",
            status="executed" if ok else "failed",
            detail=detail,
            url=preview_url,
        )

    @classmethod
    def _execute_dispatch(
        cls,
        channel: str,
        mode: str,
        target_addr: str,
        subject: str,
        text: str,
        auto_submit: bool,
    ) -> tuple[bool, str]:
        if channel == "email":
            return cls._dispatch_email(target_addr, subject, text)
        if mode == "phone":
            return cls._dispatch_whatsapp_phone(target_addr, text, auto_submit=auto_submit)
        return cls._dispatch_whatsapp_by_name(target_addr, text, auto_submit=auto_submit)

    @staticmethod
    def _dispatch_whatsapp_phone(phone: str, text: str, auto_submit: bool) -> tuple[bool, str]:
        digits = _digits_only(phone)
        uri = f"whatsapp://send?phone={digits}&text={quote(text)}"
        web_url = f"https://wa.me/{digits}?text={quote(text)}"

        launched_desktop = False
        if os.name == "nt" and hasattr(os, "startfile"):
            try:
                os.startfile(uri)
                launched_desktop = True
            except OSError:
                launched_desktop = False

        if not launched_desktop:
            webbrowser.open(web_url, new=2)
            return True, f"Opened WhatsApp Web draft for +{digits}."

        if auto_submit and os.name == "nt":
            ps_send = (
                "Start-Sleep -Seconds 3; "
                "$ws = New-Object -ComObject WScript.Shell; "
                "if ($ws.AppActivate('WhatsApp')) { Start-Sleep -Milliseconds 700; $ws.SendKeys('{ENTER}'); Write-Output 'SUBMITTED' } "
                "else { Write-Output 'OPENED_ONLY' }"
            )
            completed = subprocess.run(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_send],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if "SUBMITTED" in completed.stdout:
                return True, f"Sent WhatsApp message to +{digits}."
            return True, f"Opened WhatsApp Desktop with pre-filled message for +{digits}."

        return True, f"Opened WhatsApp Desktop draft for +{digits}."

    @staticmethod
    def _dispatch_whatsapp_by_name(contact_name: str, text: str, auto_submit: bool) -> tuple[bool, str]:
        """Open WhatsApp Desktop (WebView2 Chrome_WidgetWin_1), focus window, paste message, and verify send."""
        if os.name != "nt":
            return False, "WhatsApp Desktop contact-name automation requires Windows."

        if hasattr(os, "startfile"):
            try:
                os.startfile("whatsapp:")
            except OSError:
                try:
                    subprocess.Popen(["explorer.exe", "shell:AppsFolder\\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"])
                except OSError as exc:
                    return False, f"Could not open WhatsApp Desktop: {exc}"

        ascii_fallback = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", contact_name)).strip() or contact_name
        name_b64 = _ps_b64(contact_name)
        fallback_b64 = _ps_b64(ascii_fallback)
        msg_b64 = _ps_b64(text)
        auto_flag = "$true" if auto_submit else "$false"
        suffix = uuid.uuid4().hex[:6]
        header = _whatsapp_uia_header(suffix)

        ps_script = f"""
{header}
$contact = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{name_b64}'))
$fallbackContact = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{fallback_b64}'))
$msg = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{msg_b64}'))
$doSubmit = {auto_flag}

$prevClip = $null
try {{
    if ([System.Windows.Forms.Clipboard]::ContainsText()) {{
        $prevClip = [System.Windows.Forms.Clipboard]::GetText()
    }}
}} catch {{}}

if (-not (Open-ContactRow $contact $fallbackContact)) {{
    Write-Output 'CHAT_NOT_FOUND'
    exit 1
}}

$composer = Find-Composer
if ($composer -eq $null) {{
    Write-Output 'CHAT_NOT_FOUND'
    exit 1
}}

function Find-SendButton {{
    $btns = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
    foreach ($b in $btns) {{
        if ($b.Current.Name -eq 'Send') {{ return $b }}
    }}
    return $null
}}

$sendBtn = $null
for ($attempt = 0; $attempt -lt 2; $attempt++) {{
    Focus-WhatsApp
    Click-El $composer | Out-Null
    try {{ $composer.SetFocus() }} catch {{}}
    Start-Sleep -Milliseconds 200
    [System.Windows.Forms.Clipboard]::SetText($msg, [System.Windows.Forms.TextDataFormat]::UnicodeText)
    Start-Sleep -Milliseconds 120
    [JarvisWin32_{suffix}]::SendCtrlKey(0x56)
    Start-Sleep -Milliseconds 450
    $sendBtn = Find-SendButton
    if ($sendBtn -ne $null) {{ break }}
}}

if ($sendBtn -eq $null) {{
    if ($prevClip -ne $null) {{
        try {{ [System.Windows.Forms.Clipboard]::SetText($prevClip) }} catch {{}}
    }}
    Write-Output 'PASTE_NOT_CONFIRMED'
    exit 1
}}

if ($doSubmit) {{
    $inv = $null
    if ($sendBtn.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$inv)) {{
        $inv.Invoke()
    }} else {{
        Click-El $sendBtn | Out-Null
    }}
    Start-Sleep -Milliseconds 300
    if ((Find-SendButton) -ne $null) {{
        [JarvisWin32_{suffix}]::SendEnter()
    }}
}}

if ($prevClip -ne $null) {{
    Start-Sleep -Milliseconds 250
    try {{ [System.Windows.Forms.Clipboard]::SetText($prevClip) }} catch {{}}
}}

Write-Output ('SENT_TO:' + $composer.Current.Name)
"""
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        out = completed.stdout.strip()
        if "SENT_TO:" in out:
            chat_label = out.split("SENT_TO:", 1)[1].strip()
            verb = "Sent" if auto_submit else "Prepared"
            return True, f"{verb} WhatsApp message ({chat_label})."
        if "CHAT_NOT_FOUND" in out:
            return False, f"Could not find a WhatsApp chat matching '{contact_name}'."
        if "PASTE_NOT_CONFIRMED" in out:
            return False, f"Opened '{contact_name}' in WhatsApp Desktop, but could not confirm message input focus."
        return False, f"Could not send WhatsApp message to '{contact_name}' ({completed.stderr.strip() or out})."

    @classmethod
    def whatsapp_action(
        cls, action: str, target: str = "", extra: str = "", execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        """Run any WhatsApp Desktop action: open_chat, voice_call, video_call, contact_info,
        clear_chat, delete_chat, mute_chat, pin_chat, archive_chat, mark_unread,
        block_contact, close_chat, open_section, or send_file.
        """
        act = action.strip().lower().replace(" ", "_")
        supported = (
            set(_WHATSAPP_MENU_PATTERNS)
            | {"open_chat", "voice_call", "video_call", "contact_info", "open_section", "send_file", "delete_message"}
        )
        if act not in supported:
            detail = f"Unsupported WhatsApp action '{action}'."
            return {"ok": False, "error": detail}, ActionResult(
                type="whatsapp_action", target=target or action, status="failed", detail=detail
            )

        label_target = target or extra or act
        if not execute:
            detail = f"Prepared WhatsApp action '{act}' for '{label_target}'."
            return {"ok": True, "status": "planned", "detail": detail}, ActionResult(
                type="whatsapp_action", target=label_target, status="planned", detail=detail
            )

        if os.name != "nt":
            detail = "WhatsApp Desktop automation requires Windows."
            return {"ok": False, "error": detail}, ActionResult(
                type="whatsapp_action", target=label_target, status="failed", detail=detail
            )

        if hasattr(os, "startfile"):
            try:
                digits = _digits_only(target)
                if act == "open_chat" and len(digits) >= 8 and not re.search(r"[a-zA-Z]", target):
                    os.startfile(f"whatsapp://send?phone={digits}")
                    detail = f"Opened WhatsApp chat for +{digits}."
                    return {"ok": True, "detail": detail}, ActionResult(
                        type="whatsapp_action", target=f"+{digits}", status="executed", detail=detail
                    )
                os.startfile("whatsapp:")
            except OSError:
                pass

        suffix = uuid.uuid4().hex[:6]
        header = _whatsapp_uia_header(suffix)

        # Section / Filter navigation (no contact required)
        if act == "open_section":
            sec_key = (target or extra).strip().lower().replace(" ", "_")
            sec_name = _WHATSAPP_SECTION_NAMES.get(sec_key, target or extra)
            sec_b64 = _ps_b64(sec_name)
            ps_body = f"""
{header}
$sec = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{sec_b64}'))
$btns = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
foreach ($b in $btns) {{
    if ($b.Current.Name -ieq $sec) {{
        Click-El $b | Out-Null
        Write-Output ('ACTION_OK:' + $sec)
        exit 0
    }}
}}
Write-Output 'SECTION_NOT_FOUND'
exit 1
"""
        else:
            ascii_fallback = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", target)).strip() or target
            name_b64 = _ps_b64(target)
            fallback_b64 = _ps_b64(ascii_fallback)

            if act == "open_chat":
                action_block = "Write-Output ('ACTION_OK:Opened ' + $contact)"
            elif act in {"voice_call", "video_call", "contact_info"}:
                btn_match = {
                    "voice_call": "^Voice call$",
                    "video_call": "^Video call$",
                    "contact_info": "^Contact info",
                }[act]
                action_block = f"""
$btns = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
foreach ($b in $btns) {{
    $r = $b.Current.BoundingRectangle
    if ($b.Current.Name -match '{btn_match}' -and $r.Left -ge 600 -and $r.Top -le 160) {{
        Click-El $b | Out-Null
        Write-Output ('ACTION_OK:' + $b.Current.Name)
        exit 0
    }}
}}
Write-Output 'HEADER_BUTTON_NOT_FOUND'
exit 1
"""
            elif act == "send_file":
                file_b64 = _ps_b64(extra)
                action_block = f"""
$filePath = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{file_b64}'))
$btns = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
$attachBtn = $null
foreach ($b in $btns) {{
    if ($b.Current.Name -eq 'Attach') {{ $attachBtn = $b; break }}
}}
if ($attachBtn -eq $null) {{ Write-Output 'ATTACH_NOT_FOUND'; exit 1 }}
Click-El $attachBtn | Out-Null
Start-Sleep -Milliseconds 500
$allDesc = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$docItem = $null
foreach ($d in $allDesc) {{
    if ($d.Current.Name -match '^Document$|^Photos & videos$') {{
        if ($d.Current.Name -eq 'Document') {{ $docItem = $d; break }}
        if ($docItem -eq $null) {{ $docItem = $d }}
    }}
}}
if ($docItem -ne $null) {{ Click-El $docItem | Out-Null }}
Start-Sleep -Milliseconds 1000
[System.Windows.Forms.Clipboard]::SetText($filePath, [System.Windows.Forms.TextDataFormat]::UnicodeText)
Start-Sleep -Milliseconds 150
$ws.SendKeys('^v')
Start-Sleep -Milliseconds 250
$ws.SendKeys('{{ENTER}}')
Start-Sleep -Milliseconds 1400
$btns2 = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
foreach ($b in $btns2) {{
    if ($b.Current.Name -eq 'Send') {{ Click-El $b | Out-Null; Write-Output 'ACTION_OK:File sent'; exit 0 }}
}}
$ws.SendKeys('{{ENTER}}')
Write-Output 'ACTION_OK:File attached and sent'
"""
            elif act == "delete_message":
                snippet_b64 = _ps_b64(extra)
                action_block = f"""
$snippet = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{snippet_b64}'))
$allDesc = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$targetEl = $null
$bestTop = -1
foreach ($d in $allDesc) {{
    $r = $d.Current.BoundingRectangle
    if ($r.Left -ge 650 -and $r.Top -ge 160 -and $r.Top -le 920 -and $r.Width -gt 0 -and $r.Height -gt 0) {{
        $nm = $d.Current.Name
        if ($snippet -ne '') {{
            if ($nm -and $nm.ToLower().Contains($snippet.ToLower())) {{
                if ($r.Top -ge $bestTop) {{ $bestTop = $r.Top; $targetEl = $d }}
            }}
        }} else {{
            if (($d.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button -and $nm -match 'Delivered|Read|Sent') -or ($r.Left -ge 1150 -and $d.Current.ControlType -eq [System.Windows.Automation.ControlType]::Group)) {{
                if ($r.Top -ge $bestTop) {{ $bestTop = $r.Top; $targetEl = $d }}
            }}
        }}
    }}
}}
if ($targetEl -eq $null) {{ Write-Output 'MESSAGE_BUBBLE_NOT_FOUND'; exit 1 }}
$tr = $targetEl.Current.BoundingRectangle
$rx = [int]($tr.Left + ($tr.Width / 2) - 25)
if ($rx -lt 700) {{ $rx = [int]($tr.Left + ($tr.Width / 2)) }}
$ry = [int]($tr.Top + ($tr.Height / 2))
Focus-WhatsApp
[JarvisWin32_{suffix}]::RightClickAt($rx, $ry)
Start-Sleep -Milliseconds 500

$menuDesc = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$delItem = $null
foreach ($d in $menuDesc) {{
    $ct = $d.Current.ControlType.ProgrammaticName
    if (($ct -match 'MenuItem|Button|ListItem') -and $d.Current.Name -match '^Delete( message)?$') {{
        $delItem = $d; break
    }}
}}
if ($delItem -eq $null) {{ Write-Output 'DELETE_MENU_NOT_FOUND'; exit 1 }}
Click-El $delItem | Out-Null
Start-Sleep -Milliseconds 600

$btnsAfter = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
$confBtn = $null
foreach ($b in $btnsAfter) {{
    if ($b.Current.Name -match '^Delete for everyone$') {{ $confBtn = $b; break }}
}}
if ($confBtn -eq $null) {{
    foreach ($b in $btnsAfter) {{
        if ($b.Current.Name -match '^Delete( for me)?$') {{ $confBtn = $b; break }}
    }}
}}
if ($confBtn -eq $null) {{ Write-Output 'DELETE_CONFIRM_NOT_FOUND'; exit 1 }}
Click-El $confBtn | Out-Null
Write-Output 'ACTION_OK:Deleted message'
"""
            else:
                menu_pat, confirm_pat = _WHATSAPP_MENU_PATTERNS[act]
                confirm_block = (
                    f"""
Start-Sleep -Milliseconds 600
$btnsAfter = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
foreach ($b in $btnsAfter) {{
    if ($b.Current.Name -match '{confirm_pat}') {{
        Click-El $b | Out-Null
        break
    }}
}}
"""
                    if confirm_pat
                    else ""
                )
                action_block = f"""
$menuBtn = $null
$btns = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
foreach ($b in $btns) {{
    $r = $b.Current.BoundingRectangle
    if ($b.Current.Name -eq 'Menu' -and $r.Left -ge 650 -and $r.Top -le 150) {{ $menuBtn = $b }}
}}
if ($menuBtn -eq $null) {{ Write-Output 'MENU_NOT_FOUND'; exit 1 }}
Click-El $menuBtn | Out-Null
Start-Sleep -Milliseconds 500
$allDesc = $waWeb.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$menuItem = $null
foreach ($d in $allDesc) {{
    $ct = $d.Current.ControlType.ProgrammaticName
    if (($ct -match 'MenuItem|Button|ListItem') -and $d.Current.Name -match '{menu_pat}') {{
        $menuItem = $d; break
    }}
}}
if ($menuItem -eq $null) {{ Write-Output 'MENU_ITEM_NOT_FOUND'; exit 1 }}
Click-El $menuItem | Out-Null
{confirm_block}
Write-Output 'ACTION_OK:Done'
"""

            ps_body = f"""
{header}
$contact = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{name_b64}'))
$fallbackContact = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{fallback_b64}'))
if (-not (Open-ContactRow $contact $fallbackContact)) {{
    Write-Output 'CHAT_NOT_FOUND'
    exit 1
}}
{action_block}
"""

        completed = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", ps_body],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        out = completed.stdout.strip()
        if "ACTION_OK:" in out:
            summary = out.split("ACTION_OK:", 1)[1].strip()
            detail = f"Executed WhatsApp '{act}' for '{label_target}' ({summary})."
            return {"ok": True, "detail": detail}, ActionResult(
                type="whatsapp_action", target=label_target, status="executed", detail=detail
            )
        detail = f"WhatsApp '{act}' failed for '{label_target}' ({completed.stderr.strip() or out})."
        return {"ok": False, "error": detail}, ActionResult(
            type="whatsapp_action", target=label_target, status="failed", detail=detail
        )

    @classmethod
    def manage_whatsapp_chat(cls, contact_name: str, action: str = "clear", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
        """Clear or delete a WhatsApp chat conversation by contact name in WhatsApp Desktop."""
        act = action.strip().lower()
        if act not in {"clear", "delete"}:
            detail = f"Unsupported WhatsApp chat action '{action}'. Use 'clear' or 'delete'."
            return {"ok": False, "error": detail}, ActionResult(
                type="whatsapp_chat", target=contact_name, status="failed", detail=detail
            )
        return cls.whatsapp_action(f"{act}_chat", target=contact_name, execute=execute)

    @staticmethod
    def _dispatch_email(email: str, subject: str, text: str) -> tuple[bool, str]:
        mailto_url = f"mailto:{quote(email)}?subject={quote(subject or 'Message from JARVIS')}&body={quote(text)}"
        if os.name == "nt" and hasattr(os, "startfile"):
            try:
                os.startfile(mailto_url)
                return True, f"Opened default email client draft to {email}."
            except OSError:
                pass
        webbrowser.open(mailto_url, new=2)
        return True, f"Opened email draft to {email}."

    def confirm_and_send(
        self, draft_id: str | None = None, auto_submit: bool = True, execute: bool = True
    ) -> tuple[dict[str, Any], ActionResult]:
        """Confirm and send a pending message draft."""
        draft = self._get_draft(draft_id)
        if draft is None:
            detail = "No pending message draft found to confirm."
            return {"ok": False, "error": detail}, ActionResult(
                type="send_message", target="Message", status="failed", detail=detail
            )

        if draft.get("status") != "pending_confirmation":
            detail = f"Draft {draft['id']} is already '{draft.get('status')}'."
            return {"ok": False, "error": detail}, ActionResult(
                type="send_message", target=draft["recipient_name"], status="skipped", detail=detail
            )

        if not execute or not self.automation_enabled:
            detail = f"Prepared send for {draft['id']} to {draft['recipient_name']}."
            return {"ok": True, "status": "planned", "draft": draft}, ActionResult(
                type="send_message",
                target=draft["recipient_name"],
                status="planned",
                detail=detail,
                url=draft.get("url"),
            )

        mode = draft.get("mode") or ("email" if draft["channel"] == "email" else "phone")
        ok, detail = self._execute_dispatch(
            channel=draft["channel"],
            mode=mode,
            target_addr=draft["recipient_target"],
            subject=draft.get("subject", ""),
            text=draft["message"],
            auto_submit=auto_submit,
        )

        with self._lock:
            for item in self._drafts:
                if item["id"] == draft["id"]:
                    item["status"] = "sent" if ok else "failed"
                    item["sent_at"] = _utc_now_iso()
                    item["detail"] = detail
                    break
            self._save_drafts()

        return {"ok": ok, "detail": detail, "draft_id": draft["id"]}, ActionResult(
            type="send_message",
            target=f"{draft['channel'].title()}: {draft['recipient_name']}",
            status="executed" if ok else "failed",
            detail=detail,
            url=draft.get("url"),
        )

    def cancel_draft(self, draft_id: str | None = None) -> tuple[dict[str, Any], ActionResult]:
        """Cancel a pending message draft."""
        draft = self._get_draft(draft_id)
        if draft is None or draft.get("status") != "pending_confirmation":
            detail = "No pending message draft found to cancel."
            return {"ok": False, "error": detail}, ActionResult(
                type="cancel_message", target="Message", status="failed", detail=detail
            )

        with self._lock:
            for item in self._drafts:
                if item["id"] == draft["id"]:
                    item["status"] = "cancelled"
                    item["cancelled_at"] = _utc_now_iso()
                    break
            self._save_drafts()

        detail = f"Cancelled message draft {draft['id']} to {draft['recipient_name']}."
        return {"ok": True, "detail": detail, "draft_id": draft["id"]}, ActionResult(
            type="cancel_message",
            target=draft["recipient_name"],
            status="executed",
            detail=detail,
        )
