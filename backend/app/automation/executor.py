"""Safe PC and browser action executor for JARVIS."""

from __future__ import annotations

import webbrowser
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from app.ai.intent_parser import ParsedIntent
from app.automation.app_launcher import AppLauncher
from app.memory.memory_store import MemoryStore
from app.models.schemas import ActionResult
from app.utils.helpers import build_google_search_url, build_youtube_search_url, resolve_website_url

if TYPE_CHECKING:
    from app.automation.system_tools import SystemTools


@dataclass
class ExecutionOutcome:
    """Result of executing a parsed JARVIS command intent."""

    handled: bool
    reply: str = ""
    actions: list[ActionResult] = field(default_factory=list)


class CommandExecutor:
    """Executes non-LLM intents (time/date, memory, browser URLs, and installed apps)."""

    def __init__(
        self,
        memory: MemoryStore,
        automation_enabled: bool = True,
        app_launcher: AppLauncher | None = None,
        system_tools: SystemTools | None = None,
    ) -> None:
        self.memory = memory
        self.automation_enabled = automation_enabled
        self.app_launcher = app_launcher or AppLauncher()
        self.system_tools = system_tools

    def _open_url(self, url: str, target_label: str, action_type: str, execute: bool) -> ActionResult:
        if not execute or not self.automation_enabled:
            return ActionResult(
                type=action_type,
                target=target_label,
                status="planned",
                detail=f"Prepared link for {target_label}",
                url=url,
            )
        try:
            opened = webbrowser.open(url, new=2)
            return ActionResult(
                type=action_type,
                target=target_label,
                status="executed" if opened else "planned",
                detail=f"Opened {target_label} in your browser.",
                url=url,
            )
        except Exception as exc:  # noqa: BLE001
            return ActionResult(
                type=action_type,
                target=target_label,
                status="failed",
                detail=f"Could not launch browser automatically: {exc}",
                url=url,
            )

    def _launch_app(self, app_key: str, execute: bool) -> tuple[str, ActionResult]:
        resolution = self.app_launcher.resolve(app_key)
        if resolution is None:
            fallback_url = resolve_website_url(app_key)
            if fallback_url:
                return app_key, self._open_url(fallback_url, app_key, "open_website", execute)
            if app_key == "whatsapp":
                return "WhatsApp Web", self._open_url(
                    "https://web.whatsapp.com", "WhatsApp Web", "open_website", execute
                )
            return app_key, ActionResult(
                type="open_app",
                target=app_key,
                status="failed",
                detail=f"No installed application or website matched '{app_key}'.",
            )

        if not execute or not self.automation_enabled:
            return resolution.display_name, ActionResult(
                type="open_app",
                target=resolution.display_name,
                status="planned",
                detail=f"Prepared launch for {resolution.display_name}.",
            )

        try:
            self.app_launcher.launch_resolution(resolution)
            return resolution.display_name, ActionResult(
                type="open_app",
                target=resolution.display_name,
                status="executed",
                detail=f"Launched {resolution.display_name}.",
            )
        except OSError as exc:
            return resolution.display_name, ActionResult(
                type="open_app",
                target=resolution.display_name,
                status="failed",
                detail=f"Could not launch {resolution.display_name}: {exc}",
            )

    def execute(self, parsed: ParsedIntent, language: str = "en", execute_actions: bool = True) -> ExecutionOutcome:
        """Execute a recognized intent, or return handled=False so Groq chat handles it."""
        intent = parsed.intent

        if intent == "get_time":
            now_str = datetime.now().strftime("%I:%M %p").lstrip("0")
            reply = (
                f"Abhi {now_str} baj rahe hain, sir."
                if language == "hi"
                else f"The current time is {now_str}, sir."
            )
            return ExecutionOutcome(
                handled=True,
                reply=reply,
                actions=[ActionResult(type="system_info", target="time", status="executed", detail=now_str)],
            )

        if intent == "get_date":
            date_str = datetime.now().strftime("%A, %d %B %Y")
            reply = (
                f"Aaj {date_str} hai, sir."
                if language == "hi"
                else f"Today is {date_str}, sir."
            )
            return ExecutionOutcome(
                handled=True,
                reply=reply,
                actions=[ActionResult(type="system_info", target="date", status="executed", detail=date_str)],
            )

        if intent == "remember_preference":
            key = parsed.params.get("key", "note")
            value = parsed.params.get("value", "")
            self.memory.set_preference(key, value)
            reply = (
                f"Samajh gaya, sir. Main yaad rakhunga: {key} = {value}."
                if language == "hi"
                else f"Understood, sir. I'll remember that your {key} is {value}."
            )
            return ExecutionOutcome(
                handled=True,
                reply=reply,
                actions=[ActionResult(type="memory_save", target=key, status="executed", detail=value)],
            )

        if intent == "recall_memory":
            prefs = self.memory.get_preferences()
            if not prefs:
                reply = (
                    "Abhi tak aapne koi preference save nahi karwayi hai, sir."
                    if language == "hi"
                    else "You haven't asked me to save any personal preferences yet, sir."
                )
            else:
                summary = "; ".join(f"{k}: {v}" for k, v in prefs.items())
                reply = (
                    f"Mujhe yeh preferences yaad hain, sir: {summary}."
                    if language == "hi"
                    else f"Here is what I remember, sir: {summary}."
                )
            return ExecutionOutcome(handled=True, reply=reply)

        if intent == "youtube_search":
            query = parsed.params["query"]
            url = build_youtube_search_url(query)
            action = self._open_url(url, f"YouTube: {query}", "youtube_search", execute_actions)
            reply = (
                f"YouTube par '{query}' search kar raha hoon, sir."
                if language == "hi"
                else f"Searching YouTube for '{query}', sir."
            )
            return ExecutionOutcome(handled=True, reply=reply, actions=[action])

        if intent == "google_search":
            query = parsed.params["query"]
            url = build_google_search_url(query)
            action = self._open_url(url, f"Google: {query}", "google_search", execute_actions)
            reply = (
                f"Google par '{query}' search kar raha hoon, sir."
                if language == "hi"
                else f"Searching Google for '{query}', sir."
            )
            return ExecutionOutcome(handled=True, reply=reply, actions=[action])

        if intent == "open_website":
            target = parsed.params["target"]
            url = resolve_website_url(target)
            if not url:
                return ExecutionOutcome(handled=False)
            action = self._open_url(url, target, "open_website", execute_actions)
            reply = (
                f"{target} khol raha hoon, sir."
                if language == "hi"
                else f"Opening {target}, sir."
            )
            return ExecutionOutcome(handled=True, reply=reply, actions=[action])

        if intent == "open_app":
            app_key = parsed.params["app"]
            display_name, action = self._launch_app(app_key, execute_actions)
            if action.status == "failed":
                reply = (
                    f"Maaf kijiye sir, '{app_key}' naam ki koi app nahi mili."
                    if language == "hi"
                    else f"I couldn't find an installed application named '{app_key}', sir."
                )
            else:
                reply = (
                    f"{display_name} open kar raha hoon, sir."
                    if language == "hi"
                    else f"Opening {display_name}, sir."
                )
            return ExecutionOutcome(handled=True, reply=reply, actions=[action])

        if self.system_tools is not None:
            if intent == "system_status":
                res, action = self.system_tools.get_system_status()
                if res.get("ok"):
                    info = res["system"]
                    bat = (
                        f" | Battery {info['battery_percent']}%"
                        if info.get("battery_percent") is not None
                        else ""
                    )
                    reply = (
                        f"CPU {info.get('cpu_percent')}% | RAM {info.get('ram_free_gb')}/{info.get('ram_total_gb')} GB free | C: {info.get('disk_c_free_gb')}/{info.get('disk_c_total_gb')} GB free{bat}, sir."
                    )
                else:
                    reply = action.detail
                return ExecutionOutcome(handled=True, reply=reply, actions=[action])

            if intent == "media_control":
                act = parsed.params.get("action", "mute")
                _res, action = self.system_tools.media_control(act, execute=execute_actions)
                reply = f"Done, sir — {action.detail}"
                return ExecutionOutcome(handled=True, reply=reply, actions=[action])

            if intent == "set_brightness":
                level = int(parsed.params.get("level", "60"))
                _res, action = self.system_tools.set_brightness(level, execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "take_screenshot":
                _res, action = self.system_tools.take_screenshot(execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "open_setting":
                section = parsed.params.get("section", "wifi")
                _res, action = self.system_tools.open_windows_setting(section, execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "close_app":
                app_name = parsed.params.get("app", "")
                _res, action = self.system_tools.close_application(app_name, execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "empty_recycle_bin":
                _res, action = self.system_tools.empty_recycle_bin(execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "lock_pc":
                _res, action = self.system_tools.power_control("lock", execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "device_control":
                act = parsed.params.get("action", "list")
                _res, action = self.system_tools.manage_devices(action=act, execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "theme_mode":
                mode = parsed.params.get("mode", "toggle")
                _res, action = self.system_tools.toggle_dark_mode(mode=mode, execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "temp_cleanup":
                _res, action = self.system_tools.cleanup_temp_files(execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "flush_dns":
                _res, action = self.system_tools.network_diagnostics("flush_dns", execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "window_layout":
                act = parsed.params.get("action", "minimize_all")
                _res, action = self.system_tools.window_layout_control(action=act, execute=execute_actions)
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "gen_password":
                res, action = self.system_tools.generate_password_or_pin(execute=execute_actions)
                reply = f"{action.detail} Password: `{res.get('value', '')}`" if res.get("ok") else action.detail
                return ExecutionOutcome(handled=True, reply=reply, actions=[action])

            if intent == "calculate":
                _res, action = self.system_tools.calculate_expression(parsed.params.get("expr", ""))
                return ExecutionOutcome(handled=True, reply=f"{action.detail}", actions=[action])

            if intent == "stark_briefing":
                mode = parsed.params.get("mode", "briefing")
                res, sys_act = self.system_tools.get_system_status()
                info = res.get("system", {}) if res.get("ok") else {}
                hour = datetime.now().hour
                salutation = "Good morning" if hour < 12 else ("Good afternoon" if hour < 17 else "Good evening")
                now_str = datetime.now().strftime("%I:%M %p").lstrip("0")
                pending_todos = len([t for t in self.system_tools.productivity.list_todos() if not t.get("done")]) if self.system_tools.productivity else 0
                active_alarms = len(self.system_tools.alarm_scheduler.list_alarms(include_fired=False)) if self.system_tools.alarm_scheduler else 0
                bat_text = f" Battery is at {info['battery_percent']}%." if info.get("battery_percent") is not None else ""
                wifi_text = f" Uplink steady on {info['wifi_ssid']}." if info.get("wifi_ssid") else ""
                if mode == "wake":
                    reply = (
                        f"For you, sir, always. All primary systems are nominal — CPU at {info.get('cpu_percent', '--')}%, "
                        f"{info.get('ram_free_gb', '--')} GB memory available.{bat_text} At your service."
                    )
                else:
                    reply = (
                        f"{salutation}, sir. The time is {now_str}. Core diagnostics show CPU at {info.get('cpu_percent', '--')}%, "
                        f"{info.get('ram_free_gb', '--')} of {info.get('ram_total_gb', '--')} GB RAM free, "
                        f"and {info.get('disk_c_free_gb', '--')} GB free on drive C.{bat_text}{wifi_text} "
                        f"You have {pending_todos} pending task(s) and {active_alarms} active alarm(s)."
                    )
                return ExecutionOutcome(handled=True, reply=reply, actions=[sys_act])

            if intent == "protocol_clean_slate":
                _, a1 = self.system_tools.window_layout_control("minimize_all", execute=execute_actions)
                _, a2 = self.system_tools.media_control("mute", execute=execute_actions)
                reply = "Clean Slate Protocol engaged, sir. Workspace cleared and audio muted."
                return ExecutionOutcome(handled=True, reply=reply, actions=[a1, a2])

            if intent == "protocol_workshop":
                _, a1 = self.system_tools.power_plan_control("high_performance", execute=execute_actions)
                res, a2 = self.system_tools.get_system_status()
                info = res.get("system", {}) if res.get("ok") else {}
                reply = (
                    f"Workshop systems primed, sir. High-performance power plan engaged, "
                    f"CPU at {info.get('cpu_percent', '--')}%, ready for your directives."
                )
                return ExecutionOutcome(handled=True, reply=reply, actions=[a1, a2])

        return ExecutionOutcome(handled=False)
