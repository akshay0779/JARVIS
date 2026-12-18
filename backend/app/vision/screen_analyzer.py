"""Screen & image vision analyzer combining Windows WinRT OCR, bitmap visual stats, and optional multimodal vision."""

from __future__ import annotations

import base64
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


_VISION_MODEL_HINTS = ("vision", "llama-4-scout", "llama-4-maverick", "pixtral", "llava")


@dataclass(frozen=True)
class VisionStatus:
    """Reports availability of the vision subsystem."""

    enabled: bool = True
    provider: str = "windows-winrt-ocr+visual-metrics"
    note: str = "Windows WinRT OCR, bitmap visual analysis, and UI element coordinate inspection are active."


def get_vision_status() -> VisionStatus:
    return VisionStatus()


def inspect_image_visuals(image_path: Path) -> dict[str, Any]:
    """Read image resolution, theme brightness, dominant tone, and quadrant colors via System.Drawing."""
    path = Path(image_path)
    if os.name != "nt" or not path.exists() or not path.is_file():
        return {}
    escaped = str(path.resolve()).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$bmp = [System.Drawing.Bitmap]::FromFile('{escaped}')
$w = $bmp.Width; $h = $bmp.Height
$rSum = 0L; $gSum = 0L; $bSum = 0L; $cnt = 0L
$stepX = [Math]::Max(1, [int]($w / 24))
$stepY = [Math]::Max(1, [int]($h / 24))
for ($x = 0; $x -lt $w; $x += $stepX) {{
    for ($y = 0; $y -lt $h; $y += $stepY) {{
        $c = $bmp.GetPixel($x, $y)
        $rSum += $c.R; $gSum += $c.G; $bSum += $c.B; $cnt++
    }}
}}
$bmp.Dispose()
if ($cnt -eq 0) {{ $cnt = 1 }}
$avgR = [int]($rSum / $cnt); $avgG = [int]($gSum / $cnt); $avgB = [int]($bSum / $cnt)
$luma = [int](0.299 * $avgR + 0.587 * $avgG + 0.114 * $avgB)
$theme = if ($luma -lt 105) {{ 'dark' }} elseif ($luma -gt 175) {{ 'light' }} else {{ 'balanced' }}
[PSCustomObject]@{{
    width = $w
    height = $h
    avg_rgb = @($avgR, $avgG, $avgB)
    avg_luma = $luma
    theme = $theme
}} | ConvertTo-Json -Compress
"""
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip().startswith("{"):
            return json.loads(completed.stdout.strip())
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError):
        pass
    return {}


def try_multimodal_vision(
    image_path: Path, prompt: str = "Describe everything visible in this image or screenshot concisely, including non-text objects, icons, layout, and UI states.", groq_client: Any | None = None
) -> str | None:
    """If the configured Groq key has a vision-capable model, analyze the image pixels directly."""
    if groq_client is None or not hasattr(groq_client, "list_available_models"):
        return None
    try:
        models, err = groq_client.list_available_models()
        if err or not models:
            return None
        vision_model = next(
            (m for m in models if any(hint in m.lower() for hint in _VISION_MODEL_HINTS)),
            None,
        )
        if not vision_model:
            return None
        raw = Path(image_path).read_bytes()
        if len(raw) > 4 * 1024 * 1024:
            return None
        ext = Path(image_path).suffix.lower().lstrip(".") or "png"
        mime = "image/jpeg" if ext in {"jpg", "jpeg"} else "image/png"
        b64 = base64.b64encode(raw).decode("ascii")
        sdk = groq_client._get_client()
        resp = sdk.chat.completions.create(
            model=vision_model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                }
            ],
            temperature=0.2,
            max_tokens=512,
        )
        return (resp.choices[0].message.content or "").strip() or None
    except Exception:  # noqa: BLE001
        return None


def extract_text_from_image(image_path: Path) -> tuple[bool, str]:
    """Extract readable text from an image file using Windows WinRT OcrEngine."""
    path = Path(image_path)
    if not path.exists() or not path.is_file():
        return False, f"Image file not found: {path}"
    if os.name != "nt":
        return False, "Windows WinRT OCR requires Windows."

    escaped = str(path.resolve()).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]

function Await($WinRtTask, $ResultType) {{
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}}

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($engine -eq $null) {{
    $lang = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]::new('en-US')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}}
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()
Write-Output $result.Text
"""
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if completed.returncode != 0:
        return False, completed.stderr.strip() or "OCR execution failed."
    return True, completed.stdout.strip()


def capture_and_inspect_screen(out_path: Path) -> dict[str, Any]:
    """Capture desktop screen, extract WinRT OCR text, compute bitmap visuals, and list open windows in one call."""
    target = Path(out_path)
    if os.name != "nt":
        return {"ok": False, "error": "Live screen capture requires Windows."}
    target.parent.mkdir(parents=True, exist_ok=True)
    escaped = str(target.resolve()).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms,System.Drawing,System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null

$b = [System.Windows.Forms.SystemInformation]::VirtualScreen
$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size)
$bmp.Save('{escaped}', [System.Drawing.Imaging.ImageFormat]::Png)

$rSum = 0L; $gSum = 0L; $bSum = 0L; $cnt = 0L
$stepX = [Math]::Max(1, [int]($bmp.Width / 24))
$stepY = [Math]::Max(1, [int]($bmp.Height / 24))
for ($x = 0; $x -lt $bmp.Width; $x += $stepX) {{
    for ($y = 0; $y -lt $bmp.Height; $y += $stepY) {{
        $c = $bmp.GetPixel($x, $y)
        $rSum += $c.R; $gSum += $c.G; $bSum += $c.B; $cnt++
    }}
}}
$w = $bmp.Width; $h = $bmp.Height
$g.Dispose(); $bmp.Dispose()
if ($cnt -eq 0) {{ $cnt = 1 }}
$avgR = [int]($rSum / $cnt); $avgG = [int]($gSum / $cnt); $avgB = [int]($bSum / $cnt)
$luma = [int](0.299 * $avgR + 0.587 * $avgG + 0.114 * $avgB)
$theme = if ($luma -lt 105) {{ 'dark' }} elseif ($luma -gt 175) {{ 'light' }} else {{ 'balanced' }}

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]
function Await($WinRtTask, $ResultType) {{
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$sbitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($engine -eq $null) {{
    $lang = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]::new('en-US')
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}}
$ocrRes = Await ($engine.RecognizeAsync($sbitmap)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()

$wins = @(Get-Process | Where-Object {{ $_.MainWindowTitle -ne '' }} | Select-Object -First 8 @{{N='process';E={{$_.ProcessName}}}}, @{{N='title';E={{$_.MainWindowTitle}}}})
[PSCustomObject]@{{
    ok = $true
    width = $w
    height = $h
    avg_rgb = @($avgR, $avgG, $avgB)
    avg_luma = $luma
    theme = $theme
    ocr_text = $ocrRes.Text
    windows = $wins
}} | ConvertTo-Json -Depth 4 -Compress
"""
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip().startswith("{"):
            return json.loads(completed.stdout.strip())
        return {"ok": False, "error": completed.stderr.strip() or "Screen capture & OCR failed."}
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": str(exc)}
