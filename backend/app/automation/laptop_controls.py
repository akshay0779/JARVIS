"""Extended Windows laptop hardware, UI automation, network, storage, and package controls."""

from __future__ import annotations

import base64
import csv
import ctypes
import io
import json
import os
import re
import subprocess
import threading
import time
from typing import Any

from app.models.schemas import ActionResult

_SETTINGS_URIS: dict[str, tuple[str, str]] = {
    "wifi": ("Wi-Fi Settings", "ms-settings:network-wifi"),
    "network": ("Network Settings", "ms-settings:network-status"),
    "bluetooth": ("Bluetooth Settings", "ms-settings:bluetooth"),
    "display": ("Display Settings", "ms-settings:display"),
    "sound": ("Sound Settings", "ms-settings:sound"),
    "battery": ("Battery & Power Settings", "ms-settings:batterysaver"),
    "power": ("Power & Sleep Settings", "ms-settings:powersleep"),
    "storage": ("Storage Settings", "ms-settings:storagesense"),
    "updates": ("Windows Update", "ms-settings:windowsupdate"),
    "apps": ("Installed Apps", "ms-settings:appsfeatures"),
    "startup": ("Startup Apps", "ms-settings:startupapps"),
    "camera": ("Camera Privacy", "ms-settings:privacy-webcam"),
    "microphone": ("Microphone Privacy", "ms-settings:privacy-microphone"),
}


def _run_cmd(cmd: list[str], timeout: int = 15) -> tuple[int, str, str]:
    """Run a subprocess safely, converting timeouts or OS errors into clean non-zero results."""
    try:
        completed = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return completed.returncode, completed.stdout or "", completed.stderr or ""
    except subprocess.TimeoutExpired:
        return -1, "", f"Command timed out after {timeout}s."
    except OSError as exc:
        return -1, "", str(exc)


_TELEMETRY_LOCK = threading.Lock()
_TELEMETRY_CACHE: dict[str, Any] | None = None
_TELEMETRY_CACHE_TS: float = 0.0
_WIFI_CACHE_SSID: str = ""
_WIFI_CACHE_TS: float = 0.0
_LAST_CPU_SAMPLE: tuple[int, int, int] | None = None


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_byte),
        ("BatteryFlag", ctypes.c_byte),
        ("BatteryLifePercent", ctypes.c_byte),
        ("SystemStatusFlag", ctypes.c_byte),
        ("BatteryLifeTime", ctypes.c_uint32),
        ("BatteryFullLifeTime", ctypes.c_uint32),
    ]


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


def _ft_to_int(ft: _FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def _win32_cpu_percent() -> float | None:
    global _LAST_CPU_SAMPLE
    if os.name != "nt" or not hasattr(ctypes, "windll"):
        return None
    kernel32 = ctypes.windll.kernel32
    idle_t, kern_t, user_t = _FILETIME(), _FILETIME(), _FILETIME()
    if not kernel32.GetSystemTimes(ctypes.byref(idle_t), ctypes.byref(kern_t), ctypes.byref(user_t)):
        return None
    cur = (_ft_to_int(idle_t), _ft_to_int(kern_t), _ft_to_int(user_t))
    prev = _LAST_CPU_SAMPLE
    if prev is None:
        time.sleep(0.08)
        if not kernel32.GetSystemTimes(ctypes.byref(idle_t), ctypes.byref(kern_t), ctypes.byref(user_t)):
            _LAST_CPU_SAMPLE = cur
            return None
        prev = cur
        cur = (_ft_to_int(idle_t), _ft_to_int(kern_t), _ft_to_int(user_t))
    _LAST_CPU_SAMPLE = cur
    total_d = (cur[1] - prev[1]) + (cur[2] - prev[2])
    idle_d = cur[0] - prev[0]
    if total_d <= 0:
        return 0.0
    return round(max(0.0, min(100.0, ((total_d - idle_d) / total_d) * 100.0)), 1)


def _fast_top_processes(limit: int = 8) -> list[dict[str, Any]]:
    rc, out, _err = _run_cmd(["tasklist", "/FO", "CSV", "/NH"], timeout=5)
    if rc != 0 or not out.strip():
        return []
    procs: list[dict[str, Any]] = []
    reader = csv.reader(io.StringIO(out))
    for row in reader:
        if len(row) < 5:
            continue
        raw_name = row[0].strip()
        name = raw_name[:-4] if raw_name.lower().endswith(".exe") else raw_name
        try:
            pid = int(row[1].strip())
        except ValueError:
            pid = 0
        digits = re.sub(r"[^0-9]", "", row[4])
        ram_mb = round(int(digits) / 1024.0, 1) if digits else 0.0
        procs.append({"name": name, "pid": pid, "ram_mb": ram_mb, "cpu_sec": None, "title": ""})
    procs.sort(key=lambda p: p["ram_mb"], reverse=True)
    return procs[:limit]


def _get_cached_wifi_ssid(force: bool = False) -> str:
    global _WIFI_CACHE_SSID, _WIFI_CACHE_TS
    now = time.monotonic()
    if not force and (now - _WIFI_CACHE_TS) < 5.0:
        return _WIFI_CACHE_SSID
    rc, out, _err = _run_cmd(["netsh", "wlan", "show", "interfaces"], timeout=4)
    ssid = ""
    if rc == 0 and out:
        match = re.search(r"^\s*SSID\s*:\s*(.+)$", out, flags=re.MULTILINE)
        if match:
            ssid = match.group(1).strip()
    _WIFI_CACHE_SSID = ssid
    _WIFI_CACHE_TS = now
    return ssid


def get_full_telemetry(force: bool = False) -> dict[str, Any]:
    """Collect CPU, RAM, battery, logical drives, Wi-Fi SSID, and top processes rapidly via Win32."""
    global _TELEMETRY_CACHE, _TELEMETRY_CACHE_TS
    now = time.monotonic()
    if not force and _TELEMETRY_CACHE is not None and (now - _TELEMETRY_CACHE_TS) < 2.0:
        return dict(_TELEMETRY_CACHE)

    with _TELEMETRY_LOCK:
        now = time.monotonic()
        if not force and _TELEMETRY_CACHE is not None and (now - _TELEMETRY_CACHE_TS) < 2.0:
            return dict(_TELEMETRY_CACHE)

        if os.name == "nt" and hasattr(ctypes, "windll"):
            kernel32 = ctypes.windll.kernel32
            mem = _MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
            ram_total_gb = round(mem.ullTotalPhys / (1024**3), 2)
            ram_free_gb = round(mem.ullAvailPhys / (1024**3), 2)

            pwr = _SYSTEM_POWER_STATUS()
            battery_percent: int | None = None
            battery_status: int | None = None
            if kernel32.GetSystemPowerStatus(ctypes.byref(pwr)):
                if 0 <= pwr.BatteryLifePercent <= 100:
                    battery_percent = int(pwr.BatteryLifePercent)
                battery_status = 2 if pwr.ACLineStatus == 1 else 1

            drives: list[dict[str, Any]] = []
            bitmask = kernel32.GetLogicalDrives()
            for idx in range(26):
                if bitmask & (1 << idx):
                    letter = chr(65 + idx)
                    root_path = f"{letter}:\\"
                    if kernel32.GetDriveTypeW(root_path) == 3:
                        avail = ctypes.c_uint64()
                        total = ctypes.c_uint64()
                        free = ctypes.c_uint64()
                        if kernel32.GetDiskFreeSpaceExW(
                            root_path, ctypes.byref(avail), ctypes.byref(total), ctypes.byref(free)
                        ):
                            drives.append(
                                {
                                    "DeviceID": f"{letter}:",
                                    "VolumeName": "",
                                    "free_gb": round(free.value / (1024**3), 2),
                                    "total_gb": round(total.value / (1024**3), 2),
                                }
                            )

            payload = {
                "ok": True,
                "cpu_percent": _win32_cpu_percent(),
                "ram_total_gb": ram_total_gb,
                "ram_free_gb": ram_free_gb,
                "battery_percent": battery_percent,
                "battery_status": battery_status,
                "wifi_ssid": _get_cached_wifi_ssid(force=force),
                "drives": drives,
                "top_processes": _fast_top_processes(limit=8),
            }
            _TELEMETRY_CACHE = payload
            _TELEMETRY_CACHE_TS = time.monotonic()
            return dict(payload)

        return {"ok": False, "error": "Win32 telemetry requires Windows."}


def list_processes(sort_by: str = "memory", limit: int = 15) -> tuple[dict[str, Any], ActionResult]:
    count = max(1, min(int(limit), 40))
    if sort_by.strip().lower() != "cpu":
        data = _fast_top_processes(limit=count)
        if data:
            detail = f"Listed top {len(data)} process(es) by {sort_by}."
            return {"ok": True, "processes": data}, ActionResult(
                type="processes", target=f"Top {len(data)}", status="executed", detail=detail
            )
    ps_cmd = (
        f"Get-Process | Sort-Object CPU -Descending | Select-Object -First {count} "
        "@{N='name';E={$_.ProcessName}}, @{N='pid';E={$_.Id}}, "
        "@{N='ram_mb';E={[math]::Round($_.WorkingSet64/1MB,1)}}, "
        "@{N='cpu_sec';E={[math]::Round($_.CPU,1)}}, @{N='title';E={$_.MainWindowTitle}} | ConvertTo-Json -Compress"
    )
    rc, out, err = _run_cmd(["powershell", "-NoProfile", "-Command", ps_cmd], timeout=12)
    if rc == 0 and out.strip():
        try:
            data = json.loads(out)
        except json.JSONDecodeError as exc:
            detail = f"Could not parse process list: {exc}"
            return {"ok": False, "error": detail}, ActionResult(
                type="processes", target="Processes", status="failed", detail=detail
            )
        if isinstance(data, dict):
            data = [data]
        detail = f"Listed top {len(data)} process(es) by {sort_by}."
        return {"ok": True, "processes": data}, ActionResult(
            type="processes", target=f"Top {len(data)}", status="executed", detail=detail
        )
    detail = f"Could not list processes: {err.strip()}"
    return {"ok": False, "error": detail}, ActionResult(
        type="processes", target="Processes", status="failed", detail=detail
    )


def open_windows_setting(section: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    key = section.strip().lower()
    entry = _SETTINGS_URIS.get(key)
    if not entry:
        supported = ", ".join(sorted(_SETTINGS_URIS))
        detail = f"Unknown Windows setting '{section}'. Supported: {supported}."
        return {"ok": False, "error": detail}, ActionResult(
            type="windows_setting", target=section, status="failed", detail=detail
        )
    label, uri = entry
    if not execute:
        return {"ok": True, "status": "planned", "uri": uri}, ActionResult(
            type="windows_setting", target=label, status="planned", detail=f"Prepared opening {label}."
        )
    if os.name == "nt" and hasattr(os, "startfile"):
        os.startfile(uri)
        detail = f"Opened {label}."
        return {"ok": True, "detail": detail}, ActionResult(
            type="windows_setting", target=label, status="executed", detail=detail
        )
    detail = "Windows Settings URIs require Windows."
    return {"ok": False, "error": detail}, ActionResult(
        type="windows_setting", target=label, status="failed", detail=detail
    )


def wifi_control(action: str = "list", ssid: str = "", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    act = action.strip().lower()
    if act == "connect":
        if not ssid.strip():
            detail = "Wi-Fi SSID name is required to connect."
            return {"ok": False, "error": detail}, ActionResult(
                type="wifi", target="Connect", status="failed", detail=detail
            )
        if not execute:
            return {"ok": True, "status": "planned"}, ActionResult(
                type="wifi", target=ssid, status="planned", detail=f"Prepared connecting to Wi-Fi '{ssid}'."
            )
        rc, out_raw, err_raw = _run_cmd(["netsh", "wlan", "connect", f"name={ssid.strip()}"], timeout=12)
        ok = rc == 0
        out = (out_raw or err_raw).strip()
        return {"ok": ok, "detail": out}, ActionResult(
            type="wifi", target=ssid, status="executed" if ok else "failed", detail=out or f"Connect {ssid}"
        )

    rc, out_raw, _err = _run_cmd(["netsh", "wlan", "show", "networks"], timeout=12)
    ssids = re.findall(r"SSID\s+\d+\s*:\s*(.+)", out_raw)
    cleaned = [s.strip() for s in ssids if s.strip()]
    detail = f"Found {len(cleaned)} visible Wi-Fi network(s)."
    return {"ok": rc == 0, "networks": cleaned}, ActionResult(
        type="wifi", target="Wi-Fi Scan", status="executed" if rc == 0 else "failed", detail=detail
    )


def mouse_control(
    action: str = "click", x: int | None = None, y: int | None = None, delta: int = -240, execute: bool = True
) -> tuple[dict[str, Any], ActionResult]:
    act = action.strip().lower()
    if act not in {"move", "click", "double_click", "right_click", "scroll"}:
        detail = f"Unsupported mouse action '{action}'."
        return {"ok": False, "error": detail}, ActionResult(
            type="mouse", target=action, status="failed", detail=detail
        )
    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="mouse", target=act, status="planned", detail=f"Prepared mouse {act} at ({x}, {y})."
        )
    if os.name != "nt" or not hasattr(ctypes, "windll"):
        detail = "Mouse control requires Windows."
        return {"ok": False, "error": detail}, ActionResult(
            type="mouse", target=act, status="failed", detail=detail
        )

    user32 = ctypes.windll.user32
    if x is not None and y is not None:
        user32.SetCursorPos(int(x), int(y))

    if act == "click":
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
    elif act == "double_click":
        for _ in range(2):
            user32.mouse_event(0x0002, 0, 0, 0, 0)
            user32.mouse_event(0x0004, 0, 0, 0, 0)
    elif act == "right_click":
        user32.mouse_event(0x0008, 0, 0, 0, 0)
        user32.mouse_event(0x0010, 0, 0, 0, 0)
    elif act == "scroll":
        user32.mouse_event(0x0800, 0, 0, int(delta), 0)

    detail = f"Executed mouse '{act}'" + (f" at ({x}, {y})." if x is not None and y is not None else ".")
    return {"ok": True, "detail": detail}, ActionResult(
        type="mouse", target=act, status="executed", detail=detail
    )


def click_ui_element(window_title: str, element_name: str, execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    """Focus any open desktop window by title and click a UI control matching element_name."""
    if not execute:
        detail = f"Prepared clicking '{element_name}' in '{window_title}'."
        return {"ok": True, "status": "planned", "detail": detail}, ActionResult(
            type="ui_click", target=element_name, status="planned", detail=detail
        )
    if os.name != "nt":
        detail = "UI Automation clicking requires Windows."
        return {"ok": False, "error": detail}, ActionResult(
            type="ui_click", target=element_name, status="failed", detail=detail
        )

    win_b64 = base64.b64encode(window_title.encode("utf-8")).decode("ascii")
    el_b64 = base64.b64encode(element_name.encode("utf-8")).decode("ascii")
    ps_script = f"""
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class JarvisUniversalUI {{
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, uint dwData, UIntPtr dwExtraInfo);
    [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
    public static void ForceFG(IntPtr target) {{
        IntPtr fg = GetForegroundWindow();
        uint pid;
        uint fgThread = fg != IntPtr.Zero ? GetWindowThreadProcessId(fg, out pid) : 0;
        uint cur = GetCurrentThreadId();
        keybd_event(0x12, 0, 0, UIntPtr.Zero);
        keybd_event(0x12, 0, 2, UIntPtr.Zero);
        if (fgThread != 0 && fgThread != cur) AttachThreadInput(cur, fgThread, true);
        ShowWindow(target, 9);
        BringWindowToTop(target);
        SetForegroundWindow(target);
        if (fgThread != 0 && fgThread != cur) AttachThreadInput(cur, fgThread, false);
    }}
    public static void ClickAt(int x, int y) {{
        SetCursorPos(x, y);
        System.Threading.Thread.Sleep(60);
        mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero);
        mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
    }}
}}
"@
$wTitle = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{win_b64}'))
$eName = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{el_b64}'))
$root = [System.Windows.Automation.AutomationElement]::RootElement
$wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
$targetWin = $null
foreach ($w in $wins) {{
    if ($w.Current.Name -and $w.Current.Name.ToLower().Contains($wTitle.ToLower())) {{
        $targetWin = $w
        if ($w.Current.ClassName -eq 'Chrome_WidgetWin_1') {{ break }}
    }}
}}
if ($targetWin -eq $null) {{ Write-Output 'WINDOW_NOT_FOUND'; exit 1 }}
$hwnd = [IntPtr]$targetWin.Current.NativeWindowHandle
if ($hwnd -ne [IntPtr]::Zero) {{ [JarvisUniversalUI]::ForceFG($hwnd) }}
Start-Sleep -Milliseconds 300

$desc = $targetWin.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$hit = $null
foreach ($d in $desc) {{
    $nm = $d.Current.Name
    if ($nm -and $nm.ToLower().Contains($eName.ToLower())) {{
        $r = $d.Current.BoundingRectangle
        if ($r.Width -gt 0 -and $r.Height -gt 0) {{ $hit = $d; break }}
    }}
}}
if ($hit -eq $null) {{ Write-Output 'ELEMENT_NOT_FOUND'; exit 1 }}
$hr = $hit.Current.BoundingRectangle
[JarvisUniversalUI]::ClickAt([int]($hr.Left + $hr.Width / 2), [int]($hr.Top + $hr.Height / 2))
Write-Output ('CLICKED:' + $hit.Current.Name)
"""
    _rc, out_raw, err_raw = _run_cmd(["powershell", "-NoProfile", "-Command", ps_script], timeout=20)
    out = out_raw.strip()
    if "CLICKED:" in out:
        clicked_name = out.split("CLICKED:", 1)[1].strip()
        detail = f"Clicked '{clicked_name}' in '{window_title}'."
        return {"ok": True, "detail": detail}, ActionResult(
            type="ui_click", target=clicked_name, status="executed", detail=detail
        )
    detail = f"Could not click '{element_name}' in '{window_title}' ({out or err_raw.strip()})."
    return {"ok": False, "error": detail}, ActionResult(
        type="ui_click", target=element_name, status="failed", detail=detail
    )


def winget_packages(action: str = "search", query: str = "", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    act = action.strip().lower()
    if act not in {"search", "list", "install"}:
        detail = f"Unsupported winget action '{action}'. Use 'search', 'list', or 'install'."
        return {"ok": False, "error": detail}, ActionResult(
            type="winget", target=query or action, status="failed", detail=detail
        )
    if act in {"search", "install"} and not query.strip():
        detail = f"Package name or query is required for winget {act}."
        return {"ok": False, "error": detail}, ActionResult(
            type="winget", target=act, status="failed", detail=detail
        )
    if act == "install" and not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="winget", target=query, status="planned", detail=f"Prepared installing '{query}' via winget."
        )

    if act == "list":
        cmd = ["winget", "list", "--accept-source-agreements"]
    elif act == "search":
        cmd = ["winget", "search", query.strip(), "--accept-source-agreements"]
    else:
        cmd = [
            "winget",
            "install",
            query.strip(),
            "--silent",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ]

    rc, out_raw, err_raw = _run_cmd(cmd, timeout=90)
    out = (out_raw or err_raw).strip()[:4000]
    ok = rc == 0
    detail = f"winget {act} {query}".strip() if ok else f"winget {act} failed: {out}"
    return {"ok": ok, "output": out}, ActionResult(
        type="winget", target=query or "Installed Apps", status="executed" if ok else "failed", detail=detail
    )


def empty_recycle_bin(execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="recycle_bin", target="Recycle Bin", status="planned", detail="Prepared emptying Recycle Bin."
        )
    # Use native Win32 SHEmptyRecycleBinW first (no UI, no confirmation, no PowerShell cold-start);
    # 0 = S_OK, 0x8000FFFF (-2147418113 signed) = already empty.
    if os.name == "nt" and hasattr(ctypes, "windll"):
        try:
            hr = ctypes.c_int32(ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x07)).value
            if hr in (0, -2147418113):
                detail = (
                    "Recycle Bin is already empty."
                    if hr == -2147418113
                    else "Emptied Windows Recycle Bin."
                )
                return {"ok": True, "detail": detail}, ActionResult(
                    type="recycle_bin", target="Recycle Bin", status="executed", detail=detail
                )
        except OSError:
            pass

    rc, _out, err = _run_cmd(
        ["powershell", "-NoProfile", "-Command", "Clear-RecycleBin -Force -ErrorAction SilentlyContinue"],
        timeout=120,
    )
    ok = rc == 0
    detail = "Emptied Windows Recycle Bin." if ok else f"Failed: {err.strip()}"
    return {"ok": ok, "detail": detail}, ActionResult(
        type="recycle_bin", target="Recycle Bin", status="executed" if ok else "failed", detail=detail
    )
