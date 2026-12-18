"""FastAPI application entrypoint for JARVIS."""

from __future__ import annotations

import threading

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai.agent import JarvisAgent
from app.ai.groq_client import GroqClient
from app.ai.intent_parser import parse_intent
from app.ai.trainer import TrainingStore
from app.api.routes import router
from app.automation.alarm_scheduler import AlarmScheduler, _trigger_windows_alert
from app.automation.automations import AutomationEngine
from app.automation.executor import CommandExecutor
from app.automation.messaging import MessagingService
from app.automation.productivity import ProductivityStore
from app.automation.system_tools import SystemTools
from app.config import Settings, get_settings
from app.memory.memory_store import MemoryStore
from app.voice.speech_service import BackgroundVoiceDaemon


def create_app(
    settings: Settings | None = None,
    groq_client: GroqClient | None = None,
    memory: MemoryStore | None = None,
    start_alarm_thread: bool = True,
) -> FastAPI:
    """Create and configure the JARVIS FastAPI application."""
    cfg = settings or get_settings()
    mem = memory or MemoryStore(data_dir=cfg.data_dir)
    ai_client = groq_client or GroqClient(settings=cfg)
    alarm_scheduler = AlarmScheduler(data_dir=cfg.data_dir, start_thread=start_alarm_thread)
    messaging_service = MessagingService(
        data_dir=cfg.data_dir,
        automation_enabled=cfg.enable_local_automation,
    )
    productivity_store = ProductivityStore(data_dir=cfg.data_dir)
    automation_engine = AutomationEngine(
        data_dir=cfg.data_dir,
        on_complete=lambda rule, outcome: _trigger_windows_alert(
            f"{rule['name']}: {str(outcome.get('reply', ''))[:140]}",
            "automation",
        ),
        start_thread=start_alarm_thread,
    )
    system_tools = SystemTools(
        automation_enabled=cfg.enable_local_automation,
        alarm_scheduler=alarm_scheduler,
        messaging=messaging_service,
        productivity=productivity_store,
        automations=automation_engine,
        memory=mem,
        groq_client=ai_client,
    )
    voice_daemon = BackgroundVoiceDaemon(
        data_dir=cfg.data_dir,
        auto_start=start_alarm_thread,
    )
    executor = CommandExecutor(
        memory=mem,
        automation_enabled=cfg.enable_local_automation,
        app_launcher=system_tools.app_launcher,
        system_tools=system_tools,
    )
    training = TrainingStore(data_dir=cfg.data_dir)
    agent = JarvisAgent(groq_client=ai_client, system_tools=system_tools, memory=mem, training=training)

    if start_alarm_thread:
        def _warmup() -> None:
            try:
                system_tools.app_launcher.get_catalog()
                system_tools.get_full_telemetry()
                if not training.get_summary().get("pc_profile"):
                    training.scan_laptop_profile(system_tools)
                if ai_client.is_configured():
                    ai_client.list_available_models()
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=_warmup, name="jarvis-warmup", daemon=True).start()

    def _run_automation_prompt(prompt: str) -> dict[str, object]:
        parsed = parse_intent(prompt)
        outcome = executor.execute(parsed, language="en", execute_actions=cfg.enable_local_automation)
        if outcome.handled:
            return {"success": True, "reply": outcome.reply}
        res = agent.run(
            user_message=prompt,
            history=[],
            language="en",
            execute_actions=cfg.enable_local_automation,
            confirm_before_send=False,
        )
        return {"success": res.success, "reply": res.reply}

    automation_engine.set_runner(_run_automation_prompt)
    voice_daemon.set_command_runner(lambda prompt: str(_run_automation_prompt(prompt).get("reply", "")))

    app = FastAPI(title="JARVIS AI Assistant API", version="0.5.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = cfg
    app.state.memory = mem
    app.state.groq_client = ai_client
    app.state.alarms = alarm_scheduler
    app.state.messaging = messaging_service
    app.state.productivity = productivity_store
    app.state.automations = automation_engine
    app.state.system_tools = system_tools
    app.state.voice_daemon = voice_daemon
    app.state.executor = executor
    app.state.training = training
    app.state.agent = agent

    app.include_router(router)
    return app


app = create_app()
