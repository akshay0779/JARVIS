"""Shared URL and text helpers."""

from __future__ import annotations

import re
from urllib.parse import quote_plus

KNOWN_WEBSITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "whatsapp": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com",
    "linkedin": "https://www.linkedin.com",
    "reddit": "https://www.reddit.com",
    "stackoverflow": "https://stackoverflow.com",
}


def build_youtube_search_url(query: str) -> str:
    """Build a safe YouTube search results URL."""
    return f"https://www.youtube.com/results?search_query={quote_plus(query.strip())}"


def build_google_search_url(query: str) -> str:
    """Build a safe Google search URL."""
    return f"https://www.google.com/search?q={quote_plus(query.strip())}"


def resolve_website_url(target: str) -> str | None:
    """Resolve a known site keyword or domain name into an HTTPS URL."""
    cleaned = target.strip().lower().rstrip(".")
    if not cleaned:
        return None
    if cleaned in KNOWN_WEBSITES:
        return KNOWN_WEBSITES[cleaned]
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+(/[^\s]*)?", cleaned):
        return f"https://{cleaned}"
    return None
