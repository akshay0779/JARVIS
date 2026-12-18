"""Extended full-computer Windows controls: UI inspection, services, devices, registry, startup/env, archives, and UAC elevation."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from app.automation.laptop_controls import _run_cmd
from app.models.schemas import ActionResult

if os.name == "nt":
    import winreg
else:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]


_PROTECTED_HIVE_ROOTS = {"HKEY_CLASSES_ROOT", "HKCR"}


def _parse_reg_path(raw_path: str) -> tuple[int, str, str] | None:
    if winreg is None:
        return None
    cleaned = raw_path.strip().replace("/", "\\")
    cleaned = re.sub(r"^(Registry::)", "", cleaned, flags=re.IGNORECASE).strip("\\")
    parts = cleaned.split("\\", 1)
    root_name = parts[0].upper().rstrip(":")
    subkey = parts[1] if len(parts) > 1 else ""
    roots = {
        "HKCU": winreg.HKEY_CURRENT_USER,
        "HKEY_CURRENT_USER": winreg.HKEY_CURRENT_USER,
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE,
        "HKCR": winreg.HKEY_CLASSES_ROOT,
        "HKEY_CLASSES_ROOT": winreg.HKEY_CLASSES_ROOT,
        "HKU": winreg.HKEY_USERS,
        "HKEY_USERS": winreg.HKEY_USERS,
    }
    hive = roots.get(root_name)
    if hive is None:
        return None
    return hive, subkey, root_name


def inspect_ui_elements(window_title: str, limit: int = 35) -> tuple[dict[str, Any], ActionResult]:
    """Inspect clickable UI buttons, inputs, tabs, and menu items inside an open desktop window."""
    if os.name != "nt":
        detail = "UI inspection requires Windows."
        return {"ok": False, "error": detail}, ActionResult(
            type="ui_inspect", target=window_title, status="failed", detail=detail
        )

    win_b64 = base64.b64encode(window_title.encode("utf-8")).decode("ascii")
    cap = max(5, min(int(limit), 80))
    ps_script = f"""
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$wTitle = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{win_b64}'))
$root = [System.Windows.Automation.AutomationElement]::RootElement
$wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
$targetWin = $null
foreach ($w in $wins) {{
    if ($w.Current.Name -and $w.Current.Name.ToLower().Contains($wTitle.ToLower())) {{
        $targetWin = $w
        break
    }}
}}
if ($targetWin -eq $null) {{ Write-Output 'WINDOW_NOT_FOUND'; exit 1 }}
$desc = $targetWin.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$items = New-Object System.Collections.Generic.List[object]
foreach ($d in $desc) {{
    $nm = $d.Current.Name
    $r = $d.Current.BoundingRectangle
    if ($nm -and $r.Width -gt 0 -and $r.Height -gt 0) {{
        $ctype = ($d.Current.ControlType.ProgrammaticName -replace '^ControlType\\.','')
        if ($ctype -in @('Button','Edit','MenuItem','TabItem','CheckBox','ComboBox','Hyperlink','ListItem')) {{
            $items.Add([PSCustomObject]@{{
                name = $nm
                type = $ctype
                x = [int]($r.Left + $r.Width / 2)
                y = [int]($r.Top + $r.Height / 2)
            }})
            if ($items.Count -ge {cap}) {{ break }}
        }}
    }}
}}
[PSCustomObject]@{{ window = $targetWin.Current.Name; elements = $items }} | ConvertTo-Json -Depth 4 -Compress
"""
    rc, out_raw, err_raw = _run_cmd(["powershell", "-NoProfile", "-Command", ps_script], timeout=15)
    out = out_raw.strip()
    if rc == 0 and out and out.startswith("{"):
        try:
            data = json.loads(out)
            els = data.get("elements") or []
            if isinstance(els, dict):
                els = [els]
            detail = f"Inspected {len(els)} UI control(s) in '{data.get('window', window_title)}'."
            return {"ok": True, "window": data.get("window", window_title), "elements": els}, ActionResult(
                type="ui_inspect", target=window_title, status="executed", detail=detail
            )
        except json.JSONDecodeError:
            pass
    detail = f"Could not inspect '{window_title}' ({out or err_raw.strip()})."
    return {"ok": False, "error": detail}, ActionResult(
        type="ui_inspect", target=window_title, status="failed", detail=detail
    )


def manage_services(
    action: str = "list", service_name: str = "", filter_text: str = "", execute: bool = True
) -> tuple[dict[str, Any], ActionResult]:
    """List Windows services or start/stop/restart a service."""
    act = action.strip().lower()
    if act not in {"list", "start", "stop", "restart"}:
        detail = f"Unsupported service action '{action}'. Use 'list', 'start', 'stop', or 'restart'."
        return {"ok": False, "error": detail}, ActionResult(
            type="service_control", target=service_name or action, status="failed", detail=detail
        )

    if act == "list":
        needle = filter_text.strip().replace("'", "")
        where = (
            f"Where-Object {{ $_.Name -like '*{needle}*' -or $_.DisplayName -like '*{needle}*' }} | "
            if needle
            else ""
        )
        ps_cmd = (
            f"Get-Service | {where}Select-Object -First 25 Name, DisplayName, @{{N='Status';E={{$_.Status.ToString()}}}} | "
            "ConvertTo-Json -Compress"
        )
        rc, out, err = _run_cmd(["powershell", "-NoProfile", "-Command", ps_cmd], timeout=12)
        if rc == 0 and out.strip():
            data = json.loads(out)
            if isinstance(data, dict):
                data = [data]
            detail = f"Listed {len(data)} Windows service(s)."
            return {"ok": True, "services": data}, ActionResult(
                type="service_control", target="Services", status="executed", detail=detail
            )
        detail = f"Failed listing services: {err.strip()}"
        return {"ok": False, "error": detail}, ActionResult(
            type="service_control", target="Services", status="failed", detail=detail
        )

    if not service_name.strip():
        detail = "Service name is required."
        return {"ok": False, "error": detail}, ActionResult(
            type="service_control", target=act, status="failed", detail=detail
        )

    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="service_control", target=service_name, status="planned", detail=f"Prepared {act} on service '{service_name}'."
        )

    safe_svc = service_name.strip().replace("'", "")
    cmdlet = {"start": "Start-Service", "stop": "Stop-Service", "restart": "Restart-Service"}[act]
    rc, _out, err = _run_cmd(
        ["powershell", "-NoProfile", "-Command", f"{cmdlet} -Name '{safe_svc}' -ErrorAction Stop"],
        timeout=20,
    )
    ok = rc == 0
    detail = f"Service '{service_name}' {act}ed." if ok else f"Service {act} failed (may require Admin): {err.strip()}"
    return {"ok": ok, "detail": detail}, ActionResult(
        type="service_control", target=service_name, status="executed" if ok else "failed", detail=detail
    )


def manage_devices(
    action: str = "list", category: str = "all", device_name: str = "", execute: bool = True
) -> tuple[dict[str, Any], ActionResult]:
    """List hardware/Bluetooth/USB/Audio devices or toggle Bluetooth radio."""
    act = action.strip().lower()
    if act in {"bluetooth_on", "bluetooth_off"}:
        state_target = "On" if act == "bluetooth_on" else "Off"
        if not execute:
            return {"ok": True, "status": "planned"}, ActionResult(
                type="device_control", target="Bluetooth", status="planned", detail=f"Prepared turning Bluetooth {state_target}."
            )
        ps_cmd = f"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
Function Await($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioState,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$bt = $radios | Where-Object {{ $_.Kind -eq 'Bluetooth' }} | Select-Object -First 1
if (-not $bt) {{ Write-Output 'NO_BT_RADIO'; exit 1 }}
Await ($bt.SetStateAsync([Windows.Devices.Radios.RadioState]::{state_target})) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
Write-Output 'BT_OK'
"""
        rc, out, err = _run_cmd(["powershell", "-NoProfile", "-Command", ps_cmd], timeout=15)
        ok = rc == 0 and "BT_OK" in out
        detail = f"Turned Bluetooth {state_target}." if ok else f"Bluetooth toggle failed: {out.strip() or err.strip()}"
        return {"ok": ok, "detail": detail}, ActionResult(
            type="device_control", target="Bluetooth", status="executed" if ok else "failed", detail=detail
        )

    cat = category.strip().lower()
    class_filter = {
        "bluetooth": "Bluetooth",
        "usb": "USB",
        "audio": "AudioEndpoint",
        "camera": "Camera",
        "display": "Monitor",
        "network": "Net",
        "disk": "DiskDrive",
    }.get(cat, "")
    where_parts = ["$_.Status -eq 'OK'"]
    if class_filter:
        where_parts.append(f"$_.Class -eq '{class_filter}'")
    if device_name.strip():
        safe_dev = device_name.strip().replace("'", "")
        where_parts.append(f"$_.FriendlyName -like '*{safe_dev}*'")
    where_clause = " -and ".join(where_parts)
    ps_cmd = (
        f"Get-PnpDevice | Where-Object {{ {where_clause} }} | "
        "Select-Object -First 25 Class, FriendlyName, Status, InstanceId | ConvertTo-Json -Compress"
    )
    rc, out, err = _run_cmd(["powershell", "-NoProfile", "-Command", ps_cmd], timeout=12)
    if rc == 0 and out.strip():
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        detail = f"Found {len(data)} connected {category} device(s)."
        return {"ok": True, "devices": data}, ActionResult(
            type="device_control", target=f"Devices ({category})", status="executed", detail=detail
        )
    detail = f"Device query failed: {err.strip()}"
    return {"ok": False, "error": detail}, ActionResult(
        type="device_control", target=category, status="failed", detail=detail
    )


def registry_control(
    action: str = "read",
    key_path: str = "",
    value_name: str = "",
    value_data: str = "",
    value_type: str = "REG_SZ",
    execute: bool = True,
) -> tuple[dict[str, Any], ActionResult]:
    """Read, write, or delete Windows Registry keys/values via native winreg."""
    if winreg is None:
        detail = "Registry control requires Windows."
        return {"ok": False, "error": detail}, ActionResult(
            type="registry", target=key_path, status="failed", detail=detail
        )
    act = action.strip().lower()
    parsed = _parse_reg_path(key_path)
    if parsed is None:
        detail = f"Invalid registry path '{key_path}'. Start with HKCU\\ or HKLM\\."
        return {"ok": False, "error": detail}, ActionResult(
            type="registry", target=key_path, status="failed", detail=detail
        )
    hive, subkey, root_name = parsed

    if act == "read":
        try:
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
                if value_name.strip():
                    val, rtype = winreg.QueryValueEx(key, value_name.strip())
                    detail = f"Read {root_name}\\{subkey}\\{value_name.strip()}"
                    return {"ok": True, "value": val, "type": rtype}, ActionResult(
                        type="registry", target=value_name, status="executed", detail=detail
                    )
                num_subkeys, num_values, _ = winreg.QueryInfoKey(key)
                values: dict[str, Any] = {}
                for idx in range(min(num_values, 40)):
                    nm, val, _ = winreg.EnumValue(key, idx)
                    values[nm or "(Default)"] = str(val)[:300]
                subkeys = [winreg.EnumKey(key, idx) for idx in range(min(num_subkeys, 40))]
                detail = f"Read {len(values)} value(s) and {len(subkeys)} subkey(s)."
                return {"ok": True, "values": values, "subkeys": subkeys}, ActionResult(
                    type="registry", target=key_path, status="executed", detail=detail
                )
        except OSError as exc:
            detail = f"Registry read failed: {exc}"
            return {"ok": False, "error": detail}, ActionResult(
                type="registry", target=key_path, status="failed", detail=detail
            )

    if root_name in _PROTECTED_HIVE_ROOTS:
        detail = f"Refusing write/delete on {root_name}."
        return {"ok": False, "error": detail}, ActionResult(
            type="registry", target=key_path, status="skipped", detail=detail
        )

    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="registry", target=key_path, status="planned", detail=f"Prepared registry {act} on {key_path}."
        )

    try:
        if act == "set":
            reg_type = winreg.REG_DWORD if value_type.upper() == "REG_DWORD" else winreg.REG_SZ
            val_obj: Any = int(value_data) if reg_type == winreg.REG_DWORD else str(value_data)
            with winreg.CreateKeyEx(hive, subkey, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, value_name, 0, reg_type, val_obj)
            detail = f"Set {key_path}\\{value_name or '(Default)'}."
            return {"ok": True, "detail": detail}, ActionResult(
                type="registry", target=value_name or key_path, status="executed", detail=detail
            )
        if act == "delete_value":
            with winreg.OpenKey(hive, subkey, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, value_name)
            detail = f"Deleted value '{value_name}' from {key_path}."
            return {"ok": True, "detail": detail}, ActionResult(
                type="registry", target=value_name, status="executed", detail=detail
            )
    except (OSError, ValueError) as exc:
        detail = f"Registry {act} failed: {exc}"
        return {"ok": False, "error": detail}, ActionResult(
            type="registry", target=key_path, status="failed", detail=detail
        )

    detail = f"Unsupported registry action '{action}'."
    return {"ok": False, "error": detail}, ActionResult(
        type="registry", target=action, status="failed", detail=detail
    )


def manage_startup_and_env(
    action: str = "list_startup", name: str = "", value: str = "", execute: bool = True
) -> tuple[dict[str, Any], ActionResult]:
    """List/add/remove Windows user startup apps and environment variables."""
    act = action.strip().lower()
    run_key = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
    env_key = r"HKCU\Environment"

    if act == "list_startup":
        return registry_control("read", run_key)
    if act == "add_startup":
        if not name.strip() or not value.strip():
            detail = "Startup item name and command value are required."
            return {"ok": False, "error": detail}, ActionResult(
                type="startup", target=name or "Startup", status="failed", detail=detail
            )
        return registry_control("set", run_key, value_name=name.strip(), value_data=value.strip(), execute=execute)
    if act == "remove_startup":
        return registry_control("delete_value", run_key, value_name=name.strip(), execute=execute)
    if act == "list_env":
        if name.strip():
            val = os.environ.get(name.strip())
            detail = f"Read env '{name.strip()}'."
            return {"ok": val is not None, "name": name.strip(), "value": val}, ActionResult(
                type="env", target=name.strip(), status="executed" if val is not None else "failed", detail=detail
            )
        sample = {k: os.environ[k] for k in sorted(os.environ)[:40]}
        return {"ok": True, "env": sample}, ActionResult(
            type="env", target="Environment", status="executed", detail=f"Loaded {len(sample)} env variable(s)."
        )
    if act == "set_env":
        if not name.strip():
            detail = "Environment variable name is required."
            return {"ok": False, "error": detail}, ActionResult(
                type="env", target="Set Env", status="failed", detail=detail
            )
        if execute:
            os.environ[name.strip()] = value
        return registry_control("set", env_key, value_name=name.strip(), value_data=value, execute=execute)

    detail = f"Unsupported action '{action}'."
    return {"ok": False, "error": detail}, ActionResult(
        type="startup_env", target=action, status="failed", detail=detail
    )


def archive_files(
    action: str, source_path: Path, destination_path: Path, execute: bool = True
) -> tuple[dict[str, Any], ActionResult]:
    """Compress files/folders into a .zip archive or extract an archive anywhere on disk."""
    act = action.strip().lower()
    if not source_path.exists():
        detail = f"Source not found: {source_path}"
        return {"ok": False, "error": detail}, ActionResult(
            type="archive", target=str(source_path), status="failed", detail=detail
        )
    if act not in {"zip", "unzip"}:
        detail = f"Unsupported archive action '{action}'. Use 'zip' or 'unzip'."
        return {"ok": False, "error": detail}, ActionResult(
            type="archive", target=action, status="failed", detail=detail
        )
    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="archive", target=str(destination_path), status="planned", detail=f"Prepared {act} -> {destination_path}."
        )
    try:
        if act == "zip":
            base_no_ext = destination_path.with_suffix("") if destination_path.suffix.lower() == ".zip" else destination_path
            base_no_ext.parent.mkdir(parents=True, exist_ok=True)
            if source_path.is_dir():
                out_zip = shutil.make_archive(str(base_no_ext), "zip", str(source_path))
            else:
                out_zip = shutil.make_archive(
                    str(base_no_ext), "zip", root_dir=str(source_path.parent), base_dir=source_path.name
                )
            detail = f"Created archive at {out_zip}."
            return {"ok": True, "path": out_zip, "detail": detail}, ActionResult(
                type="archive", target=out_zip, status="executed", detail=detail
            )
        destination_path.mkdir(parents=True, exist_ok=True)
        shutil.unpack_archive(str(source_path), str(destination_path))
        detail = f"Extracted {source_path.name} to {destination_path}."
        return {"ok": True, "path": str(destination_path), "detail": detail}, ActionResult(
            type="archive", target=str(destination_path), status="executed", detail=detail
        )
    except (OSError, shutil.ReadError, ValueError) as exc:
        detail = f"Archive {act} failed: {exc}"
        return {"ok": False, "error": detail}, ActionResult(
            type="archive", target=str(source_path), status="failed", detail=detail
        )


def path_info_or_rename(
    action: str, target_path: Path, new_name: str = "", execute: bool = True
) -> tuple[dict[str, Any], ActionResult]:
    """Get detailed metadata/SHA-256 hash of a file/folder, or rename it."""
    if not target_path.exists():
        detail = f"Path not found: {target_path}"
        return {"ok": False, "error": detail}, ActionResult(
            type="file_ops", target=str(target_path), status="failed", detail=detail
        )
    act = action.strip().lower()
    if act == "rename":
        if not new_name.strip():
            detail = "New name is required for rename."
            return {"ok": False, "error": detail}, ActionResult(
                type="file_ops", target=str(target_path), status="failed", detail=detail
            )
        dest = target_path.with_name(Path(new_name.strip()).name)
        if not execute:
            return {"ok": True, "status": "planned"}, ActionResult(
                type="file_ops", target=str(dest), status="planned", detail=f"Prepared rename -> {dest.name}."
            )
        target_path.rename(dest)
        detail = f"Renamed '{target_path.name}' to '{dest.name}'."
        return {"ok": True, "path": str(dest), "detail": detail}, ActionResult(
            type="file_ops", target=dest.name, status="executed", detail=detail
        )

    st = target_path.stat()
    info: dict[str, Any] = {
        "path": str(target_path),
        "is_dir": target_path.is_dir(),
        "size_bytes": st.st_size,
        "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
    }
    if target_path.is_file() and st.st_size <= 50 * 1024 * 1024:
        h = hashlib.sha256()
        with target_path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        info["sha256"] = h.hexdigest()
    detail = f"Inspected {target_path.name} ({st.st_size} bytes)."
    return {"ok": True, "info": info}, ActionResult(
        type="file_ops", target=target_path.name, status="executed", detail=detail
    )


def run_elevated_powershell(command: str, reason: str = "", execute: bool = True) -> tuple[dict[str, Any], ActionResult]:
    """Launch a PowerShell command with Windows UAC Administrator elevation prompt."""
    if not execute:
        return {"ok": True, "status": "planned"}, ActionResult(
            type="admin_shell", target=reason or "Admin PowerShell", status="planned", detail=f"Prepared elevated command: {command}"
        )
    if os.name != "nt":
        detail = "UAC elevation requires Windows."
        return {"ok": False, "error": detail}, ActionResult(
            type="admin_shell", target=reason or "Admin PowerShell", status="failed", detail=detail
        )
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    wrapper = f"Start-Process powershell.exe -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -EncodedCommand {encoded}'"
    rc, _out, err = _run_cmd(["powershell", "-NoProfile", "-Command", wrapper], timeout=20)
    ok = rc == 0
    detail = (
        f"Triggered Administrator UAC elevation for: {reason or 'command'}."
        if ok
        else f"Elevation cancelled or failed: {err.strip()}"
    )
    return {"ok": ok, "detail": detail}, ActionResult(
        type="admin_shell", target=reason or "Admin PowerShell", status="executed" if ok else "failed", detail=detail
    )
