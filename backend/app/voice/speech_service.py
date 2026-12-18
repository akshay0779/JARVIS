"""Voice subsystem status and always-on Windows background 'Hey JARVIS' speech daemon."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class VoiceStatus:
    """Reports voice capability status (browser Web Speech + OS background daemon)."""

    frontend_web_speech_supported: bool = True
    backend_tts_enabled: bool = os.name == "nt"
    wake_word_enabled: bool = True


def get_voice_status() -> VoiceStatus:
    return VoiceStatus()


def speak_windows_tts(text: str) -> tuple[bool, str]:
    """Speak text aloud on the laptop speakers using native Windows SAPI SpeechSynthesizer."""
    cleaned = re.sub(r"[*`_#]+", " ", text).strip()[:700]
    if not cleaned:
        return False, "No text to speak."
    if os.name != "nt":
        return False, "Windows TTS requires Windows."
    ps_cmd = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$gb = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'en-GB' -and $_.Enabled } | Select-Object -First 1; "
        "if ($gb) { $s.SelectVoice($gb.VoiceInfo.Name) } else { try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Male) } catch {} }; "
        "$s.Rate = 1; "
        f"$s.Speak([System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{_b64(cleaned)}')))"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        ok = completed.returncode == 0
        return ok, "Spoke reply aloud." if ok else (completed.stderr.strip() or "TTS failed.")
    except (subprocess.SubprocessError, OSError) as exc:
        return False, str(exc)


def _b64(text: str) -> str:
    import base64

    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _extract_wake_command(transcript: str) -> str | None:
    lowered = transcript.strip().lower()
    match = re.search(r"\b(?:hey\s+)?jarvis\b[,:\s]*(.*)$", lowered)
    if not match:
        return None
    cmd = transcript[match.start(1) :].strip()
    return cmd


class BackgroundVoiceDaemon:
    """Runs an OS-level Windows SpeechRecognitionEngine listening for 'Hey JARVIS' without a browser tab."""

    def __init__(
        self,
        data_dir: Path,
        command_runner: Callable[[str], str] | None = None,
        auto_start: bool = True,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "voice_config.json"
        self.command_runner = command_runner
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._state: dict[str, Any] = self._load_config()
        self._running = False
        self._last_heard = ""
        self._last_reply = ""
        self._last_error = ""
        self._trigger_count = 0

        if auto_start and self._state.get("background_enabled", False):
            self.start()

    def _load_config(self) -> dict[str, Any]:
        if self.config_path.exists():
            try:
                return json.loads(self.config_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
        return {"background_enabled": False}

    def _save_config(self) -> None:
        try:
            self.config_path.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        except OSError:
            pass

    def set_command_runner(self, runner: Callable[[str], str]) -> None:
        self.command_runner = runner

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "supported": os.name == "nt",
                "background_enabled": bool(self._state.get("background_enabled", False)),
                "running": self._running,
                "last_heard": self._last_heard,
                "last_reply": self._last_reply,
                "last_error": self._last_error,
                "trigger_count": self._trigger_count,
            }

    def start(self) -> dict[str, Any]:
        with self._lock:
            self._state["background_enabled"] = True
            self._save_config()
            if os.name != "nt":
                self._last_error = "OS background voice listener requires Windows."
                return self.status()
            if self._running and self._proc and self._proc.poll() is None:
                return self.status()
            self._stop_event.clear()
            self._last_error = ""
            self._thread = threading.Thread(target=self._run_loop, name="jarvis-bg-voice", daemon=True)
            self._thread.start()
        time.sleep(0.35)
        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._state["background_enabled"] = False
            self._save_config()
            self._stop_event.set()
            proc = self._proc
            self._proc = None
            self._running = False
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
        return self.status()

    def _run_loop(self) -> None:
        ps_listener = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
try {
    $rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine
    $choices = New-Object System.Speech.Recognition.Choices
    $choices.Add(@("Hey Jarvis", "Jarvis"))
    $gb = New-Object System.Speech.Recognition.GrammarBuilder
    $gb.Append($choices)
    $rec.LoadGrammar((New-Object System.Speech.Recognition.Grammar($gb)))
    $rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $rec.SetInputToDefaultAudioDevice()
    Write-Output '{"type":"ready"}'
    [Console]::Out.Flush()
    while ($true) {
        $res = $rec.Recognize([TimeSpan]::FromSeconds(4))
        if ($res -ne $null -and $res.Text) {
            $payload = @{ type = "heard"; text = $res.Text; confidence = [math]::Round($res.Confidence, 2) } | ConvertTo-Json -Compress
            Write-Output $payload
            [Console]::Out.Flush()
        }
    }
} catch {
    $err = @{ type = "error"; error = $_.Exception.Message } | ConvertTo-Json -Compress
    Write-Output $err
    [Console]::Out.Flush()
}
"""
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps_listener],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except OSError as exc:
            with self._lock:
                self._last_error = str(exc)
                self._running = False
            return

        with self._lock:
            self._proc = proc
            self._running = True

        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if self._stop_event.is_set():
                    break
                line = raw_line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    evt = json.loads(line)
                except json.JSONDecodeError:
                    continue
                etype = evt.get("type")
                if etype == "error":
                    with self._lock:
                        self._last_error = str(evt.get("error") or "Speech engine error")
                        self._running = False
                    break
                if etype == "heard":
                    heard = str(evt.get("text") or "").strip()
                    if not heard:
                        continue
                    with self._lock:
                        self._last_heard = heard
                    cmd = _extract_wake_command(heard)
                    if cmd and self.command_runner is not None:
                        reply = self.command_runner(cmd)
                        with self._lock:
                            self._last_reply = reply
                            self._trigger_count += 1
                        speak_windows_tts(reply)
                    elif cmd == "" and self.command_runner is not None:
                        with self._lock:
                            self._trigger_count += 1
                            self._last_reply = "Yes sir, listening."
                        speak_windows_tts("Yes sir, listening.")
        finally:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
            with self._lock:
                if self._proc is proc:
                    self._proc = None
                self._running = False
