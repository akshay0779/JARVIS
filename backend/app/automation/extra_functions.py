"""Additional high-utility Windows controls: window layout, dark mode, power plans, network tools, temp cleanup, passwords, and notifications."""

from __future__ import annotations

import ast
import ctypes
import json
import math
import operator
import os
import re
import secrets
import shutil
import string
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from app.automation.alarm_scheduler import _trigger_windows_alert
from app.automation.laptop_controls import _run_cmd
from app.models.schemas import ActionResult
from app.voice.speech_service import speak_windows_tts

if os.name == "nt":
    import winreg
else:  # pragma: no cover
    winreg = None  # type: ignore[assignment]


_POWER_SCHEMES = {
    "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "high_performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
    "power_saver": "a1841308-3541-4fab-bc81-f71556f20b4a",
}

_SAFE_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_SAFE_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _eval_math_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BIN_OPS:
        return float(_SAFE_BIN_OPS[type(node.op)](_eval_math_node(node.left), _eval_math_node(node.right)))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARY_OPS:
        return float(_SAFE_UNARY_OPS[type(node.op)](_eval_math_node(node.operand)))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and len(node.args) == 1:
        fn_map = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "abs": abs, "round": round}
        fn = fn_map.get(node.func.id)
        if fn is not None:
            return float(fn(_eval_math_node(node.args[0])))
    raise ValueError("Unsupported math expression")


def calculate_expression(raw_expr: str) -> tuple[dict[str, Any], ActionResult]:
    """Safely evaluate arithmetic, percentages ('18% of 2450'), or common unit conversions."""
    text = raw_expr.strip().lower()
    pct = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%\s*of\s*(\d+(?:\.\d+)?)", text)
    if pct:
        p, base = float(pct.group(1)), float(pct.group(2))
        val = round((p / 100.0) * base, 4)
        detail = f"{p:g}% of {base:g} = {val:g}"
        return {"ok": True, "result": val, "detail": detail}, ActionResult(
            type="calculator", target=raw_expr, status="executed", detail=detail
        )

    conv = re.fullmatch(
        r"(-?\d+(?:\.\d+)?)\s*(c|celsius|f|fahrenheit|km|miles|kg|lbs|gb|mb)\s+(?:to|in)\s+(c|celsius|f|fahrenheit|km|miles|kg|lbs|gb|mb)",
        text,
    )
    if conv:
        num = float(conv.group(1))
        u1, u2 = conv.group(2)[0] if conv.group(2) in {"c", "celsius", "f", "fahrenheit"} else conv.group(2), conv.group(3)[0] if conv.group(3) in {"c", "celsius", "f", "fahrenheit"} else conv.group(3)
        res_val: float | None = None
        if u1 == "c" and u2 == "f":
            res_val = (num * 9 / 5) + 32
        elif u1 == "f" and u2 == "c":
            res_val = (num - 32) * 5 / 9
        elif (u1, u2) == ("km", "miles"):
            res_val = num * 0.621371
        elif (u1, u2) == ("miles", "km"):
            res_val = num * 1.60934
        elif (u1, u2) == ("kg", "lbs"):
            res_val = num * 2.20462
        elif (u1, u2) == ("lbs", "kg"):
            res_val = num / 2.20462
        elif (u1, u2) == ("gb", "mb"):
            res_val = num * 1024
        elif (u1, u2) == ("mb", "gb"):
            res_val = num / 1024
        if res_val is not None:
            rounded = round(res_val, 4)
            detail = f"{num:g} {conv.group(2)} = {rounded:g} {conv.group(3)}"
            return {"ok": True, "result": rounded, "detail": detail}, ActionResult(
                type="calculator", target=raw_expr, status="executed", detail=detail
            )

    expr = re.sub(r"^(?:calculate|calc|what is|evaluate)\s+", "", text).replace("x", "*").replace("^", "**")
    try:
        tree = ast.parse(expr, mode="eval")
        val = _eval_math_node(tree.body)
        formatted = int(val) if val.is_integer() else round(val, 6)
        detail = f"{raw_expr.strip()} = {formatted}"
        return {"ok": True, "result": formatted, "detail": detail}, ActionResult(
            type="calculator", target=raw_expr, status="executed", detail=detail
        )
    except (SyntaxError, ValueError, ZeroDivisionError) as exc:
        detail = f"Could not evaluate '{raw_expr}': {exc}"
        return {"ok": False, "error": detail}, ActionResult(
            type="calculator", target=raw_expr, status="failed", detail=detail
        )


def window_layout_control(action: str, title_query: str = "", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    """Minimize, maximize, restore, snap left/right, or show desktop for multitasking."""
    act = action.strip().lower()
    valid = {"minimize", "maximize", "restore", "snap_left", "snap_right", "minimize_all"}
    if act not in valid:
        detail = f"Unsupported window action '{action}'. Use: {', '.join(sorted(valid))}."
        return {"ok": False, "error": detail}, ActionResult(
            type="window_layout", target=action, status="failed", detail=detail
        )
    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="window_layout", target=title_query or act, status="planned", detail=f"Prepared window {act}."
        )
    if os.name != "nt" or not hasattr(ctypes, "windll"):
        return {"ok": False, "error": "Requires Windows."}, ActionResult(
            type="window_layout", target=act, status="failed", detail="Window layout control requires Windows."
        )

    user32 = ctypes.windll.user32
    if act == "minimize_all":
        user32.keybd_event(0x5B, 0, 0, 0)  # Win
        user32.keybd_event(0x44, 0, 0, 0)  # D
        user32.keybd_event(0x44, 0, 2, 0)
        user32.keybd_event(0x5B, 0, 2, 0)
        detail = "Toggled Show Desktop (minimized all windows)."
        return {"ok": True, "detail": detail}, ActionResult(
            type="window_layout", target="Desktop", status="executed", detail=detail
        )

    if title_query.strip():
        safe = title_query.strip().replace("'", "''")
        _run_cmd(
            ["powershell", "-NoProfile", "-Command", f"$ws = New-Object -ComObject WScript.Shell; $ws.AppActivate('{safe}') | Out-Null"],
            timeout=5,
        )

    if act in {"snap_left", "snap_right"}:
        vk_arrow = 0x25 if act == "snap_left" else 0x27
        user32.keybd_event(0x5B, 0, 0, 0)
        user32.keybd_event(vk_arrow, 0, 0, 0)
        user32.keybd_event(vk_arrow, 0, 2, 0)
        user32.keybd_event(0x5B, 0, 2, 0)
        detail = f"Snapped active window {'left' if act == 'snap_left' else 'right'}."
        return {"ok": True, "detail": detail}, ActionResult(
            type="window_layout", target=title_query or "Active Window", status="executed", detail=detail
        )

    hwnd = user32.GetForegroundWindow()
    cmd_show = {"minimize": 6, "maximize": 3, "restore": 9}[act]
    if hwnd:
        user32.ShowWindow(hwnd, cmd_show)
    detail = f"Executed window {act}" + (f" on '{title_query}'." if title_query.strip() else ".")
    return {"ok": True, "detail": detail}, ActionResult(
        type="window_layout", target=title_query or "Active Window", status="executed", detail=detail
    )


def toggle_dark_mode(mode: str = "toggle", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    """Switch Windows 11/10 Apps & System theme between Dark Mode and Light Mode via Registry."""
    m = mode.strip().lower()
    if m not in {"toggle", "dark", "light"}:
        m = "toggle"
    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="theme", target=m, status="planned", detail=f"Prepared switching Windows theme ({m})."
        )
    if winreg is None:
        return {"ok": False, "error": "Requires Windows."}, ActionResult(
            type="theme", target=m, status="failed", detail="Theme control requires Windows."
        )
    subkey = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            if m == "toggle":
                try:
                    cur, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                    next_val = 0 if int(cur) == 1 else 1
                except OSError:
                    next_val = 0
            else:
                next_val = 0 if m == "dark" else 1
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, next_val)
            winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, next_val)
        label = "Dark Mode" if next_val == 0 else "Light Mode"
        if hasattr(ctypes, "windll"):
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 2, 1000, None)
        detail = f"Switched Windows theme to {label}."
        return {"ok": True, "theme": label.lower(), "detail": detail}, ActionResult(
            type="theme", target=label, status="executed", detail=detail
        )
    except OSError as exc:
        detail = f"Could not update theme: {exc}"
        return {"ok": False, "error": detail}, ActionResult(
            type="theme", target=m, status="failed", detail=detail
        )


def power_plan_control(plan: str = "list", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    """List Windows power plans or activate Balanced / High Performance / Power Saver."""
    p = plan.strip().lower().replace(" ", "_")
    if p == "list":
        rc, out, err = _run_cmd(["powercfg", "/list"], timeout=8)
        detail = "Listed Windows power plans." if rc == 0 else f"powercfg failed: {err.strip()}"
        return {"ok": rc == 0, "plans_raw": out.strip()[:1500]}, ActionResult(
            type="power_plan", target="Power Plans", status="executed" if rc == 0 else "failed", detail=detail
        )
    guid = _POWER_SCHEMES.get(p)
    if not guid:
        detail = f"Unknown power plan '{plan}'. Use: list, balanced, high_performance, power_saver."
        return {"ok": False, "error": detail}, ActionResult(
            type="power_plan", target=plan, status="failed", detail=detail
        )
    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="power_plan", target=p, status="planned", detail=f"Prepared switching power plan to {p}."
        )
    rc, _out, err = _run_cmd(["powercfg", "/setactive", guid], timeout=8)
    ok = rc == 0
    detail = f"Activated {p.replace('_', ' ').title()} power plan." if ok else f"Failed switching plan: {err.strip()}"
    return {"ok": ok, "detail": detail}, ActionResult(
        type="power_plan", target=p, status="executed" if ok else "failed", detail=detail
    )


def network_diagnostics(
    action: str = "ping", target: str = "8.8.8.8", execute: bool = True
) -> tuple[dict[str, Any], ActionResult]:
    """Run ping latency checks, fetch public IP, flush DNS cache, or list open TCP ports."""
    act = action.strip().lower()
    if act == "flush_dns":
        if not execute:
            return {"ok": True, "status": "planned"}, ActionResult(
                type="network_diag", target="DNS", status="planned", detail="Prepared flushing DNS resolver cache."
            )
        rc, out, err = _run_cmd(["powershell", "-NoProfile", "-Command", "Clear-DnsClientCache"], timeout=10)
        ok = rc == 0
        detail = "Flushed Windows DNS resolver cache." if ok else f"DNS flush failed: {(err or out).strip()}"
        return {"ok": ok, "output": out.strip(), "detail": detail}, ActionResult(
            type="network_diag", target="DNS Flush", status="executed" if ok else "failed", detail=detail
        )
    if act == "public_ip":
        try:
            with urllib.request.urlopen("https://api.ipify.org?format=json", timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            ip = data.get("ip", "")
            detail = f"Public IPv4: {ip}"
            return {"ok": True, "public_ip": ip, "detail": detail}, ActionResult(
                type="network_diag", target="Public IP", status="executed", detail=detail
            )
        except Exception as exc:  # noqa: BLE001
            detail = f"Could not fetch public IP: {exc}"
            return {"ok": False, "error": detail}, ActionResult(
                type="network_diag", target="Public IP", status="failed", detail=detail
            )
    if act == "open_ports":
        ps = "Get-NetTCPConnection -State Listen | Select-Object -First 25 LocalAddress, LocalPort, OwningProcess | ConvertTo-Json -Compress"
        rc, out, err = _run_cmd(["powershell", "-NoProfile", "-Command", ps], timeout=10)
        if rc == 0 and out.strip():
            ports = json.loads(out)
            if isinstance(ports, dict):
                ports = [ports]
            detail = f"Found {len(ports)} listening TCP port(s)."
            return {"ok": True, "ports": ports}, ActionResult(
                type="network_diag", target="Open Ports", status="executed", detail=detail
            )
        detail = f"Port scan failed: {err.strip()}"
        return {"ok": False, "error": detail}, ActionResult(
            type="network_diag", target="Open Ports", status="failed", detail=detail
        )

    host = re.sub(r"[^a-zA-Z0-9.:_-]", "", target.strip() or "8.8.8.8")
    rc, out, err = _run_cmd(["ping", "-n", "3", host], timeout=12)
    avg_match = re.search(r"Average\s*=\s*(\d+ms)", out)
    detail = f"Ping {host}: average {avg_match.group(1)}." if avg_match else (out.strip()[:140] or err.strip())
    return {"ok": rc == 0, "output": out.strip()[:1200], "detail": detail}, ActionResult(
        type="network_diag", target=host, status="executed" if rc == 0 else "failed", detail=detail
    )


def cleanup_temp_files(execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    """Safely measure and delete unlocked user %TEMP% files to reclaim disk space."""
    temp_dir = Path(tempfile.gettempdir())
    if not temp_dir.exists():
        return {"ok": False, "error": "Temp directory not found."}, ActionResult(
            type="temp_cleanup", target="TEMP", status="failed", detail="Temp directory not found."
        )
    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="temp_cleanup", target=str(temp_dir), status="planned", detail=f"Prepared cleaning {temp_dir}."
        )
    freed_bytes = 0
    removed_count = 0
    for entry in temp_dir.iterdir():
        try:
            if entry.is_file() or entry.is_symlink():
                sz = entry.stat().st_size
                entry.unlink(missing_ok=True)
                freed_bytes += sz
                removed_count += 1
            elif entry.is_dir():
                sz = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file())
                shutil.rmtree(entry, ignore_errors=False)
                freed_bytes += sz
                removed_count += 1
        except OSError:
            continue
    freed_mb = round(freed_bytes / (1024 * 1024), 2)
    detail = f"Cleaned {removed_count} temp item(s), reclaimed {freed_mb} MB."
    return {"ok": True, "removed": removed_count, "freed_mb": freed_mb, "detail": detail}, ActionResult(
        type="temp_cleanup", target="TEMP", status="executed", detail=detail
    )


def generate_password_or_pin(
    length: int = 16, copy_to_clipboard: bool = True, only_digits: bool = False, execute: bool = True
) -> tuple[dict[str, Any], ActionResult]:
    """Generate a cryptographically secure random password or PIN (optionally copying to clipboard)."""
    size = max(4, min(int(length), 64))
    alphabet = string.digits if only_digits else (string.ascii_letters + string.digits + "!@#$%^&*_-")
    value = "".join(secrets.choice(alphabet) for _ in range(size))
    copied = False
    if execute and copy_to_clipboard and os.name == "nt":
        proc = subprocess.run(["clip"], input=value, text=True, capture_output=True, check=False)
        copied = proc.returncode == 0
    kind = "PIN" if only_digits else "password"
    detail = f"Generated {size}-char {kind}" + (" and copied to clipboard." if copied else ".")
    return {"ok": True, "value": value, "copied": copied, "detail": detail}, ActionResult(
        type="password_gen", target=kind.upper(), status="executed", detail=detail
    )


def notify_and_speak(
    title: str = "JARVIS", message: str = "", speak: bool = False, execute: bool = True
) -> tuple[dict[str, Any], ActionResult]:
    """Show a native Windows desktop notification and optionally speak the message aloud."""
    if not message.strip():
        return {"ok": False, "error": "Message is required."}, ActionResult(
            type="notify", target=title, status="failed", detail="Notification message missing."
        )
    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="notify", target=title, status="planned", detail=f"Prepared notification: {message}"
        )
    _trigger_windows_alert(f"{title}: {message}", kind="reminder")
    if speak:
        speak_windows_tts(message)
    detail = f"Sent Windows notification '{title}'" + (" and spoke aloud." if speak else ".")
    return {"ok": True, "detail": detail}, ActionResult(
        type="notify", target=title, status="executed", detail=detail
    )
