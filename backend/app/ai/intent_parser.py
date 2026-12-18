"""Rule-based + natural-language intent detection for English, Hindi, and Hinglish commands."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ParsedIntent:
    """Structured command/intent extracted from a user message."""

    intent: str
    params: dict[str, str] = field(default_factory=dict)


_APP_ALIASES: dict[str, str] = {
    "calculator": "calculator",
    "calc": "calculator",
    "notepad": "notepad",
    "vs code": "vscode",
    "vscode": "vscode",
    "visual studio code": "vscode",
    "chrome": "chrome",
    "google chrome": "chrome",
    "whatsapp": "whatsapp",
    "whats app": "whatsapp",
    "whatss app": "whatsapp",
    "whatssapp": "whatsapp",
    "whatsapp app": "whatsapp",
    "whatsapp desktop": "whatsapp",
}

_WEBSITE_ALIASES: dict[str, str] = {
    "whatsapp web": "whatsapp",
    "whats app web": "whatsapp",
    "whatss app web": "whatsapp",
    "google": "google",
    "youtube": "youtube",
    "github": "github",
    "gmail": "gmail",
    "linkedin": "linkedin",
    "reddit": "reddit",
    "stackoverflow": "stackoverflow",
    "stack overflow": "stackoverflow",
    "chatgpt": "chatgpt",
    "chat gpt": "chatgpt",
}

_NON_COMMAND_PREFIXES = ("a ", "an ", "the ", "source ", "how ", "why ", "what ", "when ", "where ", "to ")

_SETTING_WORDS: dict[str, str] = {
    "wi-fi": "wifi",
    "wifi": "wifi",
    "network": "network",
    "bluetooth": "bluetooth",
    "display": "display",
    "screen": "display",
    "sound": "sound",
    "audio": "sound",
    "battery": "battery",
    "power": "power",
    "storage": "storage",
    "disk": "storage",
    "windows update": "updates",
    "update": "updates",
    "updates": "updates",
    "installed apps": "apps",
    "apps": "apps",
    "startup apps": "startup",
    "startup": "startup",
    "camera privacy": "camera",
    "microphone privacy": "microphone",
}


def _looks_like_domain_or_url(target: str) -> bool:
    if target.startswith(("http://", "https://")):
        return True
    return bool(re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+(/[^\s]*)?", target))


def parse_intent(message: str) -> ParsedIntent:
    """Classify a user prompt into a JARVIS command intent or general chat."""
    text = message.strip()
    lower = text.lower()
    cleaned_cmd = re.sub(r"[.!?]+$", "", lower).strip()
    has_multi_clause = bool(re.search(r"\b(?:and|then|aur)\b|,", cleaned_cmd))

    # 1. Time / Date queries
    if re.search(r"\b(what time is it|current time|time kya|kitne baje)\b", lower):
        return ParsedIntent(intent="get_time")
    if re.search(r"\b(today'?s date|what is the date|current date|aaj ki date|aaj ki tarikh)\b", lower):
        return ParsedIntent(intent="get_date")

    # 1a. Iron Man Stark J.A.R.V.I.S. Protocols & Briefings
    if cleaned_cmd in {
        "good morning",
        "good morning jarvis",
        "good afternoon jarvis",
        "good evening jarvis",
        "morning briefing",
        "briefing",
        "status report",
        "run diagnostics",
        "full diagnostics",
        "diagnostics",
        "are you up",
        "jarvis are you up",
        "you up",
        "jarvis wake up",
        "wake up jarvis",
    }:
        mode = "wake" if cleaned_cmd in {"are you up", "jarvis are you up", "you up", "jarvis wake up", "wake up jarvis"} else "briefing"
        return ParsedIntent(intent="stark_briefing", params={"mode": mode})

    if cleaned_cmd in {"clean slate", "clean slate protocol", "clear the deck", "stand down"}:
        return ParsedIntent(intent="protocol_clean_slate")

    if cleaned_cmd in {"suit up", "workshop mode", "deploy workspace", "mark vii", "mark 7", "engage work protocol"}:
        return ParsedIntent(intent="protocol_workshop")

    # 1b. Zero-LLM fast hardware & laptop shortcuts
    if re.fullmatch(
        r"(?:check\s+)?(?:my\s+)?(?:pc|laptop|system)\s+(?:cpu,?\s*ram,?\s*(?:and\s*)?(?:disk|storage)(?:\s*space)?|status)|"
        r"(?:system|pc|laptop|battery)\s+status|(?:check\s+)?battery(?:\s+level)?",
        cleaned_cmd,
    ):
        return ParsedIntent(intent="system_status")

    if not has_multi_clause:
        if cleaned_cmd in {"mute", "unmute", "mute audio", "mute sound", "unmute audio"}:
            return ParsedIntent(intent="media_control", params={"action": "mute"})
        if cleaned_cmd in {"volume up", "increase volume", "louder", "awaz badhao", "volume badhao"}:
            return ParsedIntent(intent="media_control", params={"action": "volume_up"})
        if cleaned_cmd in {"volume down", "decrease volume", "quieter", "awaz kam karo", "volume kam karo"}:
            return ParsedIntent(intent="media_control", params={"action": "volume_down"})
        if cleaned_cmd in {"play pause", "play/pause", "pause music", "resume music", "pause media", "play music"}:
            return ParsedIntent(intent="media_control", params={"action": "play_pause"})
        if cleaned_cmd in {"next track", "next song", "skip song"}:
            return ParsedIntent(intent="media_control", params={"action": "next_track"})
        if cleaned_cmd in {"previous track", "prev track", "previous song", "prev song"}:
            return ParsedIntent(intent="media_control", params={"action": "prev_track"})
        if cleaned_cmd in {"take screenshot", "take a screenshot", "capture screen", "screenshot", "screenshot lo"}:
            return ParsedIntent(intent="take_screenshot")
        if cleaned_cmd in {"empty recycle bin", "clear recycle bin", "recycle bin khali karo"}:
            return ParsedIntent(intent="empty_recycle_bin")
        if cleaned_cmd in {"lock pc", "lock laptop", "lock my laptop", "lock my pc", "lock screen", "lock computer"}:
            return ParsedIntent(intent="lock_pc")
        if cleaned_cmd in {"bluetooth on", "turn on bluetooth", "enable bluetooth"}:
            return ParsedIntent(intent="device_control", params={"action": "bluetooth_on"})
        if cleaned_cmd in {"bluetooth off", "turn off bluetooth", "disable bluetooth"}:
            return ParsedIntent(intent="device_control", params={"action": "bluetooth_off"})
        if cleaned_cmd in {"dark mode", "enable dark mode", "switch to dark mode"}:
            return ParsedIntent(intent="theme_mode", params={"mode": "dark"})
        if cleaned_cmd in {"light mode", "enable light mode", "switch to light mode"}:
            return ParsedIntent(intent="theme_mode", params={"mode": "light"})
        if cleaned_cmd in {"toggle dark mode", "switch theme"}:
            return ParsedIntent(intent="theme_mode", params={"mode": "toggle"})
        if cleaned_cmd in {"clean temp files", "cleanup temp files", "clear temp files", "clean junk files"}:
            return ParsedIntent(intent="temp_cleanup")
        if cleaned_cmd in {"flush dns", "clear dns cache"}:
            return ParsedIntent(intent="flush_dns")
        if cleaned_cmd in {"show desktop", "minimize all", "minimize all windows"}:
            return ParsedIntent(intent="window_layout", params={"action": "minimize_all"})
        if cleaned_cmd in {"maximize window", "maximize active window"}:
            return ParsedIntent(intent="window_layout", params={"action": "maximize"})
        if cleaned_cmd in {"minimize window", "minimize active window"}:
            return ParsedIntent(intent="window_layout", params={"action": "minimize"})
        if cleaned_cmd in {"snap left", "snap window left"}:
            return ParsedIntent(intent="window_layout", params={"action": "snap_left"})
        if cleaned_cmd in {"snap right", "snap window right"}:
            return ParsedIntent(intent="window_layout", params={"action": "snap_right"})
        if cleaned_cmd in {"generate password", "create strong password", "random password"}:
            return ParsedIntent(intent="gen_password")

        calc_match = re.fullmatch(
            r"(?:(?:calculate|calc|convert)\s+)?(\d+(?:\.\d+)?\s*%\s*of\s*\d+(?:\.\d+)?|"
            r"-?\d+(?:\.\d+)?\s*(?:c|celsius|f|fahrenheit|km|miles|kg|lbs|gb|mb)\s+(?:to|in)\s+(?:c|celsius|f|fahrenheit|km|miles|kg|lbs|gb|mb)|"
            r"(?:calculate|calc)\s+[0-9+\-*/().\s%^]+)",
            cleaned_cmd,
        )
        if calc_match:
            return ParsedIntent(intent="calculate", params={"expr": calc_match.group(1).strip()})

        bright_match = re.fullmatch(
            r"(?:set\s+)?(?:screen\s+)?brightness(?:\s+to)?\s+(\d{1,3})%?",
            cleaned_cmd,
        )
        if bright_match:
            level = max(0, min(100, int(bright_match.group(1))))
            return ParsedIntent(intent="set_brightness", params={"level": str(level)})

        setting_match = re.fullmatch(
            r"(?:open|show)\s+([a-z -]+?)\s+settings?",
            cleaned_cmd,
        )
        if setting_match:
            section_key = _SETTING_WORDS.get(setting_match.group(1).strip())
            if section_key:
                return ParsedIntent(intent="open_setting", params={"section": section_key})
        if cleaned_cmd in {"open windows update", "windows update settings", "check windows update"}:
            return ParsedIntent(intent="open_setting", params={"section": "updates"})

        close_match = re.fullmatch(r"(?:close|quit|exit|band karo)\s+([a-z0-9 .-]{2,40})", cleaned_cmd)
        if close_match:
            app_target = close_match.group(1).strip()
            if app_target and not app_target.startswith(_NON_COMMAND_PREFIXES) and len(app_target.split()) <= 4:
                return ParsedIntent(intent="close_app", params={"app": app_target})

    # 2. Remember long-term user preferences
    fav_match = re.match(
        r"^(?:my favorite|my favourite|mera favorite|mera favourite)\s+([a-z0-9 _-]{2,40}?)\s+(?:is|hai)\s+(.+)$",
        text,
        flags=re.IGNORECASE,
    )
    if fav_match:
        return ParsedIntent(
            intent="remember_preference",
            params={
                "key": f"favorite {fav_match.group(1).strip().lower()}",
                "value": fav_match.group(2).strip().rstrip("."),
            },
        )

    remember_match = re.match(r"^(?:remember that|yaad rakho ki?)\s+(.+)$", text, flags=re.IGNORECASE)
    if remember_match:
        return ParsedIntent(
            intent="remember_preference",
            params={"key": "note", "value": remember_match.group(1).strip().rstrip(".")},
        )

    # 3. Recall user preferences
    if re.search(
        r"\b(what do i prefer|what is my favorite|what's my favorite|what do you remember about me)\b",
        lower,
    ):
        return ParsedIntent(intent="recall_memory")

    # 4. YouTube search (English + Hinglish)
    yt_patterns = [
        r"(?:open\s+youtube\s+(?:and\s+)?search(?:\s+for)?)\s+(.+)$",
        r"(?:search\s+youtube\s+(?:for\s+)?|youtube\s+search\s+)(.+)$",
        r"youtube\s+(?:par|pe)\s+(.+?)\s+(?:search\s+karo|chalao|dhundo|dikhao)$",
    ]
    for pattern in yt_patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            query = match.group(1).strip().rstrip(".")
            if query:
                return ParsedIntent(intent="youtube_search", params={"query": query})

    # 5. Google search (English + Hinglish)
    google_patterns = [
        r"(?:open\s+google\s+(?:and\s+)?search(?:\s+for)?)\s+(.+)$",
        r"(?:search\s+google\s+(?:for\s+)?|google\s+search\s+)(.+)$",
        r"google\s+(?:par|pe)\s+(.+?)\s+(?:search\s+karo|dhundo)$",
    ]
    for pattern in google_patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            query = match.group(1).strip().rstrip(".")
            if query:
                return ParsedIntent(intent="google_search", params={"query": query})

    # 6. Open desktop app or website (English + Hinglish)
    open_match = re.match(r"^(?:open|launch|start)\s+(.+)$", text, flags=re.IGNORECASE)
    if not open_match:
        hinglish_open = re.match(r"^(.+?)\s+(?:kholo|open karo|chalu karo)$", text, flags=re.IGNORECASE)
        target_raw = hinglish_open.group(1).strip() if hinglish_open else ""
    else:
        target_raw = open_match.group(1).strip()

    if target_raw:
        normalized_target = re.sub(r"\s+", " ", target_raw.lower().rstrip(".!?"))
        if (
            "?" in target_raw
            or normalized_target.startswith(_NON_COMMAND_PREFIXES)
            or re.search(r"\b(?:and|then|aur)\b|,", normalized_target)
        ):
            return ParsedIntent(intent="chat")
        if normalized_target in _WEBSITE_ALIASES or _looks_like_domain_or_url(normalized_target):
            mapped_site = _WEBSITE_ALIASES.get(normalized_target, normalized_target)
            return ParsedIntent(intent="open_website", params={"target": mapped_site})
        if normalized_target in _APP_ALIASES:
            return ParsedIntent(intent="open_app", params={"app": _APP_ALIASES[normalized_target]})
        if len(normalized_target.split()) <= 5:
            return ParsedIntent(intent="open_app", params={"app": normalized_target})

    return ParsedIntent(intent="chat")
