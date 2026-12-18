"""Groq LLM client with JARVIS persona, model listing, and 404 fallback recovery."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

from groq import Groq, NotFoundError

from app.config import Settings, get_settings

_NON_CHAT_MODEL_TOKENS = ("whisper", "guard", "tts", "playai", "safeguard", "orpheus")


@dataclass
class GroqResult:
    """Structured result from a Groq chat completion call."""

    success: bool
    reply: str
    model: str | None = None
    error: str | None = None


def _build_system_prompt(language: str = "en", preferences_prompt: str = "") -> str:
    lang_instruction = (
        "Reply in natural Hindi (or Hinglish if the user uses Hinglish) while keeping Tony Stark's J.A.R.V.I.S. poise."
        if language == "hi"
        else "Reply in crisp, composed, witty British-butler English just like Tony Stark's J.A.R.V.I.S. in Iron Man."
    )
    parts = [
        "You are J.A.R.V.I.S. (Just A Rather Very Intelligent System), Tony Stark-style personal AI operating system for the user's Windows PC.",
        "Speak smoothly and conversationally so your replies sound great when read aloud—address the user naturally as 'sir', avoid cluttered Markdown tables unless explicitly asked, and keep answers sharp with occasional dry wit.",
        lang_instruction,
        "Be accurate and direct. Never fabricate files, commands, or actions you did not perform.",
    ]
    if preferences_prompt:
        parts.append(preferences_prompt)
    return "\n".join(parts)


def _is_chat_model(model_id: str) -> bool:
    lowered = model_id.lower()
    return not any(token in lowered for token in _NON_CHAT_MODEL_TOKENS)


class GroqClient:
    """Wrapper around the Groq SDK with automatic model-not-found recovery."""

    def __init__(self, settings: Settings | None = None, client: Any | None = None) -> None:
        self.settings = settings or get_settings()
        self.active_model = self.settings.groq_model
        self._client = client
        self._models_cache: list[str] = []
        self._models_cache_ts: float = 0.0
        self._models_lock = threading.Lock()

    def is_configured(self) -> bool:
        return bool(self.settings.groq_api_key)

    def _get_client(self) -> Groq:
        if self._client is None:
            self._client = Groq(api_key=self.settings.groq_api_key, timeout=25.0)
        return self._client

    def set_active_model(self, model_id: str) -> str:
        """Switch active chat model at runtime without restarting the server."""
        cleaned = model_id.strip()
        if cleaned:
            self.active_model = cleaned
        return self.active_model

    def list_available_models(self, force_refresh: bool = False) -> tuple[list[str], str | None]:
        """Query Groq for chat-capable models with a 5-minute cache for instant UI loads."""
        if not self.is_configured():
            return [], "GROQ_API_KEY is not configured in backend/.env."
        now = time.monotonic()
        with self._models_lock:
            if not force_refresh and self._models_cache and (now - self._models_cache_ts) < 300.0:
                return list(self._models_cache), None
        try:
            response = self._get_client().models.list()
            models = sorted(
                m.id for m in getattr(response, "data", []) if getattr(m, "id", None) and _is_chat_model(m.id)
            )
            with self._models_lock:
                self._models_cache = models
                self._models_cache_ts = time.monotonic()
            return models, None
        except Exception as exc:  # noqa: BLE001
            return [], f"{type(exc).__name__}: {exc}"

    def _pick_fallback_model(self, failed_model: str) -> str | None:
        available, err = self.list_available_models()
        if err or not available:
            return None
        for preferred in self.settings.groq_fallback_models:
            if preferred != failed_model and preferred in available:
                return preferred
        for model_id in available:
            if model_id != failed_model:
                return model_id
        return None

    def _create_completion(self, model: str, messages: list[dict[str, str]]) -> str:
        extra: dict[str, Any] = {}
        if "gpt-oss" in model.lower():
            extra["reasoning_effort"] = "low"
        completion = self._get_client().chat.completions.create(
            model=model,
            messages=messages,
            temperature=0.45,
            max_tokens=768,
            **extra,
        )
        content = completion.choices[0].message.content or ""
        return content.strip()

    def chat(
        self,
        user_message: str,
        history: list[dict[str, str]] | None = None,
        language: str = "en",
        preferences_prompt: str = "",
    ) -> GroqResult:
        """Send a conversation to Groq and recover cleanly from 404 model_not_found errors."""
        if not self.is_configured():
            return GroqResult(
                success=False,
                reply=(
                    "Groq API key is not configured yet, sir. Add your GROQ_API_KEY to "
                    "backend/.env and restart or retry."
                ),
                model=self.active_model,
                error="GROQ_API_KEY missing",
            )

        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": _build_system_prompt(language=language, preferences_prompt=preferences_prompt),
            }
        ]
        if history:
            messages.extend(history)
        if not history or history[-1].get("content") != user_message:
            messages.append({"role": "user", "content": user_message})

        attempted_model = self.active_model
        try:
            reply = self._create_completion(attempted_model, messages)
            return GroqResult(success=True, reply=reply, model=attempted_model)
        except NotFoundError as exc:
            fallback = self._pick_fallback_model(attempted_model)
            if fallback:
                try:
                    reply = self._create_completion(fallback, messages)
                    self.active_model = fallback
                    return GroqResult(success=True, reply=reply, model=fallback)
                except Exception as retry_exc:  # noqa: BLE001
                    return GroqResult(
                        success=False,
                        reply="I encountered an AI connection problem, sir. Please check the Groq model configuration.",
                        model=fallback,
                        error=f"Fallback model '{fallback}' failed: {retry_exc}",
                    )
            return GroqResult(
                success=False,
                reply=(
                    f"The configured Groq model '{attempted_model}' was not found or is inaccessible "
                    "for your API key, sir. Please check GET /models or update GROQ_MODEL in backend/.env."
                ),
                model=attempted_model,
                error=str(exc),
            )
        except Exception as exc:  # noqa: BLE001
            # Handle SDKs/errors that wrap 404 model_not_found without raising NotFoundError directly.
            err_text = str(exc)
            if "404" in err_text or "model_not_found" in err_text:
                fallback = self._pick_fallback_model(attempted_model)
                if fallback:
                    try:
                        reply = self._create_completion(fallback, messages)
                        self.active_model = fallback
                        return GroqResult(success=True, reply=reply, model=fallback)
                    except Exception as retry_exc:  # noqa: BLE001
                        err_text = f"Fallback '{fallback}' failed: {retry_exc}"
            return GroqResult(
                success=False,
                reply="I encountered an AI connection problem, sir. Please check the Groq API configuration.",
                model=attempted_model,
                error=err_text,
            )


if __name__ == "__main__":
    client = GroqClient()
    models, list_err = client.list_available_models()
    if list_err:
        print(f"[Groq diagnostics] {list_err}")
    else:
        print(f"[Groq diagnostics] Available chat models ({len(models)}): {', '.join(models[:10])}")
    result = client.chat("Hello JARVIS, confirm you are online in one short sentence.")
    print(f"Success: {result.success} | Model: {result.model}")
    print(f"Reply: {result.reply}")
    if result.error:
        print(f"Error: {result.error}")
