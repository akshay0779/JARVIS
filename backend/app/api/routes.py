"""HTTP endpoints for JARVIS."""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request

from app.ai.intent_parser import parse_intent
from app.ai.trainer import parse_inline_teach_command
from app.models.schemas import (
    AutomationInput,
    ChatRequest,
    ChatResponse,
    ClearMemoryRequest,
    ClearMemoryResponse,
    ContactInput,
    ContactUpdateInput,
    HealthResponse,
    HistorySessionDetail,
    HistorySessionSummary,
    LaptopActionInput,
    MessageActionResponse,
    ModelSelectInput,
    NoteInput,
    PermissionsConfig,
    TodoInput,
    TrainFeedbackInput,
    TrainRuleInput,
    VoiceSpeakInput,
    VoiceToggleInput,
)
from app.models.schemas import ActionResult
from app.vision.screen_analyzer import get_vision_status
from app.voice.speech_service import get_voice_status, speak_windows_tts

router = APIRouter()


@router.get("/")
def root(request: Request) -> dict[str, object]:
    """Basic root endpoint confirming JARVIS backend is reachable."""
    groq_client = request.app.state.groq_client
    return {
        "service": "JARVIS AI Assistant",
        "status": "online",
        "active_model": groq_client.active_model,
        "groq_configured": groq_client.is_configured(),
    }


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    """Detailed health check for frontend status indicator and diagnostics."""
    groq_client = request.app.state.groq_client
    memory = request.app.state.memory
    settings = request.app.state.settings
    return HealthResponse(
        status="ok",
        service="JARVIS",
        groq_configured=groq_client.is_configured(),
        active_model=groq_client.active_model,
        automation_enabled=settings.enable_local_automation,
        sessions_count=memory.sessions_count(),
    )


@router.get("/models")
def list_models(request: Request, refresh: bool = False) -> dict[str, object]:
    """Inspect active Groq model and list models accessible to the configured API key."""
    groq_client = request.app.state.groq_client
    models, err = groq_client.list_available_models(force_refresh=refresh)
    return {
        "active_model": groq_client.active_model,
        "groq_configured": groq_client.is_configured(),
        "available_models": models,
        "error": err,
    }


@router.post("/models/select")
def select_model(payload: ModelSelectInput, request: Request) -> dict[str, object]:
    """Switch the active Groq chat model immediately at runtime."""
    groq_client = request.app.state.groq_client
    active = groq_client.set_active_model(payload.model)
    return {
        "success": True,
        "active_model": active,
    }


@router.get("/capabilities")
def capabilities(request: Request) -> dict[str, object]:
    """Report status of JARVIS subsystems (AI, Automation, Memory, Voice, Vision)."""
    settings = request.app.state.settings
    groq_client = request.app.state.groq_client
    voice = get_voice_status()
    vision = get_vision_status()
    return {
        "ai": {"configured": groq_client.is_configured(), "model": groq_client.active_model},
        "automation": {"enabled": settings.enable_local_automation},
        "permissions": request.app.state.memory.get_permissions(),
        "voice": voice.__dict__,
        "vision": vision.__dict__,
    }


@router.get("/permissions")
def get_permissions(request: Request) -> dict[str, object]:
    """Return active full-computer permission switches."""
    return {"permissions": request.app.state.memory.get_permissions()}


@router.post("/permissions")
def update_permissions(payload: PermissionsConfig, request: Request) -> dict[str, object]:
    """Update full-computer permission switches."""
    updated = request.app.state.memory.set_permissions(payload.model_dump())
    return {"success": True, "permissions": updated}


@router.get("/voice/status")
def voice_status(request: Request) -> dict[str, object]:
    """Return browser + OS-level always-on background 'Hey JARVIS' voice status."""
    return request.app.state.voice_daemon.status()


@router.post("/voice/background")
def toggle_background_voice(payload: VoiceToggleInput, request: Request) -> dict[str, object]:
    """Start or stop the OS-level background 'Hey JARVIS' voice daemon."""
    daemon = request.app.state.voice_daemon
    state = daemon.start() if payload.enabled else daemon.stop()
    return {"success": True, **state}


@router.post("/voice/speak")
def speak_aloud(payload: VoiceSpeakInput) -> dict[str, object]:
    """Speak text aloud via Windows native SpeechSynthesizer."""
    ok, detail = speak_windows_tts(payload.text)
    return {"success": ok, "detail": detail}


@router.get("/apps")
def list_installed_apps(request: Request) -> dict[str, object]:
    """List dynamically discovered applications available for launch."""
    launcher = request.app.state.executor.app_launcher
    entries = launcher.get_catalog()
    names = sorted({entry.name for entry in entries})
    return {"count": len(names), "apps": names}


@router.get("/alarms")
def list_alarms(request: Request) -> dict[str, object]:
    """List scheduled alarms, timers, and reminders."""
    alarms = request.app.state.alarms.list_alarms(include_fired=True)
    return {"count": len(alarms), "alarms": alarms}


@router.get("/contacts")
def get_contacts(request: Request) -> dict[str, object]:
    """List saved messaging contacts."""
    contacts = request.app.state.messaging.contacts.list_contacts()
    return {"count": len(contacts), "contacts": contacts}


@router.post("/contacts")
def save_contact(payload: ContactInput, request: Request) -> dict[str, object]:
    """Create or update a contact for WhatsApp/Email messaging."""
    entry = request.app.state.messaging.contacts.save_contact(
        name=payload.name,
        phone=payload.phone,
        email=payload.email,
    )
    return {"success": True, "contact": entry}


@router.put("/contacts/{name}")
def edit_contact(name: str, payload: ContactUpdateInput, request: Request) -> dict[str, object]:
    """Edit an existing contact's name, phone number, or email."""
    updated = request.app.state.messaging.contacts.edit_contact(
        current_name=name,
        new_name=payload.new_name,
        new_phone=payload.phone or "",
        new_email=payload.email or "",
    )
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Contact '{name}' not found.")
    return {"success": True, "contact": updated}


@router.delete("/contacts/{name}")
def delete_contact(name: str, request: Request) -> dict[str, object]:
    """Delete a saved contact by name or phone number."""
    removed = request.app.state.messaging.contacts.delete_contact(name)
    if removed is None:
        raise HTTPException(status_code=404, detail=f"Contact '{name}' not found.")
    return {"success": True, "deleted": removed}


@router.get("/messages")
def list_messages(request: Request) -> dict[str, object]:
    """List pending and dispatched message drafts."""
    drafts = request.app.state.messaging.list_drafts()
    return {"count": len(drafts), "messages": drafts}


@router.post("/messages/{draft_id}/confirm", response_model=MessageActionResponse)
def confirm_message(draft_id: str, request: Request) -> MessageActionResponse:
    """Confirm and send a pending message draft."""
    result, action = request.app.state.messaging.confirm_and_send(draft_id=draft_id, auto_submit=True, execute=True)
    return MessageActionResponse(
        success=bool(result.get("ok")),
        message=result.get("detail") or result.get("error") or action.detail,
        action=action,
    )


@router.post("/messages/{draft_id}/cancel", response_model=MessageActionResponse)
def cancel_message(draft_id: str, request: Request) -> MessageActionResponse:
    """Cancel a pending message draft."""
    result, action = request.app.state.messaging.cancel_draft(draft_id=draft_id)
    return MessageActionResponse(
        success=bool(result.get("ok")),
        message=result.get("detail") or result.get("error") or action.detail,
        action=action,
    )


@router.get("/productivity")
def get_productivity(request: Request) -> dict[str, object]:
    """List saved notes and to-do tasks."""
    store = request.app.state.productivity
    return {
        "notes": store.list_notes(),
        "todos": store.list_todos(),
    }


@router.post("/notes")
def create_note(payload: NoteInput, request: Request) -> dict[str, object]:
    note = request.app.state.productivity.add_note(title=payload.title, content=payload.content)
    return {"success": True, "note": note}


@router.delete("/notes/{item_id}")
def remove_note(item_id: str, request: Request) -> dict[str, object]:
    removed = request.app.state.productivity.delete_note(item_id)
    return {"success": removed > 0, "removed": removed}


@router.post("/todos")
def create_todo(payload: TodoInput, request: Request) -> dict[str, object]:
    todo = request.app.state.productivity.add_todo(task=payload.task, due=payload.due)
    return {"success": True, "todo": todo}


@router.post("/todos/{item_id}/toggle")
def toggle_todo(item_id: str, request: Request) -> dict[str, object]:
    item = request.app.state.productivity.toggle_todo(item_id, done=None)
    if item is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    return {"success": True, "todo": item}


@router.delete("/todos/{item_id}")
def remove_todo(item_id: str, request: Request) -> dict[str, object]:
    removed = request.app.state.productivity.delete_todo(item_id)
    return {"success": removed > 0, "removed": removed}


@router.get("/automations")
def list_automations(request: Request) -> dict[str, object]:
    """List scheduled autonomous routines."""
    rules = request.app.state.automations.list_rules()
    return {"count": len(rules), "automations": rules}


@router.post("/automations")
def create_automation(payload: AutomationInput, request: Request) -> dict[str, object]:
    """Create a recurring or daily autonomous JARVIS routine."""
    rule = request.app.state.automations.add_rule(
        name=payload.name,
        prompt=payload.prompt,
        schedule_type=payload.schedule_type,
        interval_minutes=payload.interval_minutes,
        daily_time=payload.daily_time,
    )
    return {"success": True, "automation": rule}


@router.post("/automations/{rule_id}/toggle")
def toggle_automation(rule_id: str, request: Request) -> dict[str, object]:
    rule = request.app.state.automations.toggle_rule(rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Automation not found.")
    return {"success": True, "automation": rule}


@router.post("/automations/{rule_id}/run")
def run_automation(rule_id: str, request: Request) -> dict[str, object]:
    rule = request.app.state.automations.run_now(rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Automation not found.")
    return {"success": True, "automation": rule}


@router.delete("/automations/{rule_id}")
def delete_automation(rule_id: str, request: Request) -> dict[str, object]:
    removed = request.app.state.automations.delete_rule(rule_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="Automation not found.")
    return {"success": True, "deleted": removed}


@router.get("/laptop/telemetry")
def laptop_telemetry(request: Request, force: bool = False) -> dict[str, object]:
    """Return live laptop hardware telemetry, drives, Wi-Fi, and top processes."""
    return request.app.state.system_tools.get_full_telemetry(force=force)


@router.post("/laptop/action")
def laptop_action(payload: LaptopActionInput, request: Request) -> dict[str, object]:
    """Execute a direct hardware or OS control from the Laptop Control Deck."""
    tools = request.app.state.system_tools
    act = payload.action.strip().lower()
    val = (payload.value or "").strip()

    if act == "brightness":
        res, action = tools.set_brightness(int(val or 60), execute=True)
    elif act in {"volume_up", "volume_down", "mute", "play_pause", "next_track", "prev_track"}:
        res, action = tools.media_control(act, execute=True)
    elif act == "screenshot":
        res, action = tools.take_screenshot(execute=True)
    elif act == "open_setting":
        res, action = tools.open_windows_setting(val or "wifi", execute=True)
    elif act == "open_app":
        res, action = tools.open_application(val, execute=True)
    elif act == "close_app":
        res, action = tools.close_application(val, execute=True)
    elif act == "empty_recycle_bin":
        res, action = tools.empty_recycle_bin(execute=True)
    elif act == "bluetooth_on":
        res, action = tools.manage_devices(action="bluetooth_on", execute=True)
    elif act == "bluetooth_off":
        res, action = tools.manage_devices(action="bluetooth_off", execute=True)
    elif act == "toggle_dark_mode":
        res, action = tools.toggle_dark_mode(mode=val or "toggle", execute=True)
    elif act == "cleanup_temp":
        res, action = tools.cleanup_temp_files(execute=True)
    elif act == "flush_dns":
        res, action = tools.network_diagnostics(action="flush_dns", execute=True)
    elif act == "minimize_all":
        res, action = tools.window_layout_control(action="minimize_all", execute=True)
    elif act == "power_plan":
        res, action = tools.power_plan_control(plan=val or "balanced", execute=True)
    elif act in {"lock", "sleep"}:
        res, action = tools.power_control(act, execute=True)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported laptop action '{payload.action}'.")

    return {
        "success": bool(res.get("ok", True)),
        "result": res,
        "action": action,
    }


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, request: Request) -> ChatResponse:
    """Process a user message through fast intent execution or the full-PC JARVIS agent."""
    t0 = time.perf_counter()
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    memory = request.app.state.memory
    executor = request.app.state.executor
    agent = request.app.state.agent
    training = request.app.state.training

    teach_pair = parse_inline_teach_command(message)
    if teach_pair is not None:
        phrase, target_action = teach_pair
        rule = training.add_rule(phrase=phrase, action_prompt=target_action)
        memory.add_message(payload.session_id, "user", message, intent="train_rule")
        reply = f"Trained, sir. Whenever you say '{rule['phrase']}', I will run '{rule['action_prompt']}'."
        memory.add_message(payload.session_id, "assistant", reply, intent="train_rule")
        return ChatResponse(
            success=True,
            reply=reply,
            intent="train_rule",
            model="trained-rule-engine",
            latency_ms=int((time.perf_counter() - t0) * 1000),
            actions=[
                ActionResult(
                    type="training",
                    target=rule["phrase"],
                    status="executed",
                    detail=f"Learned shortcut -> {rule['action_prompt']}",
                )
            ],
            session_id=payload.session_id,
        )

    effective_message = message
    matched_rule = training.match_rule(message)
    if matched_rule is not None:
        if matched_rule.get("reply") and not matched_rule.get("action_prompt"):
            memory.add_message(payload.session_id, "user", message, intent="trained_shortcut")
            memory.add_message(payload.session_id, "assistant", matched_rule["reply"], intent="trained_shortcut")
            return ChatResponse(
                success=True,
                reply=matched_rule["reply"],
                intent="trained_shortcut",
                model="trained-rule-engine",
                latency_ms=int((time.perf_counter() - t0) * 1000),
                actions=[],
                session_id=payload.session_id,
            )
        if matched_rule.get("action_prompt"):
            effective_message = matched_rule["action_prompt"]

    parsed = parse_intent(effective_message)
    memory.add_message(payload.session_id, "user", message, intent=parsed.intent)

    outcome = executor.execute(parsed, language=payload.language, execute_actions=payload.execute_actions)
    if outcome.handled:
        memory.add_message(payload.session_id, "assistant", outcome.reply, intent=parsed.intent)
        return ChatResponse(
            success=True,
            reply=outcome.reply,
            intent=parsed.intent,
            model="trained-rule-engine" if matched_rule else "local-command-engine",
            latency_ms=int((time.perf_counter() - t0) * 1000),
            actions=outcome.actions,
            session_id=payload.session_id,
        )

    history = memory.get_llm_context(payload.session_id)
    agent_result = agent.run(
        user_message=effective_message,
        history=history,
        language=payload.language,
        execute_actions=payload.execute_actions,
        confirm_before_send=payload.confirm_before_send,
    )

    memory.add_message(payload.session_id, "assistant", agent_result.reply, intent=agent_result.intent)
    return ChatResponse(
        success=agent_result.success,
        reply=agent_result.reply,
        intent=agent_result.intent,
        model=agent_result.model,
        latency_ms=int((time.perf_counter() - t0) * 1000),
        actions=agent_result.actions,
        session_id=payload.session_id,
        error=agent_result.error,
    )


@router.get("/training")
def get_training_summary(request: Request) -> dict[str, object]:
    """Return learned custom rules, correction feedback, and scanned PC profile."""
    return request.app.state.training.get_summary()


@router.post("/training/rule")
def add_training_rule(payload: TrainRuleInput, request: Request) -> dict[str, object]:
    """Teach JARVIS a custom trigger phrase -> action or direct reply."""
    rule = request.app.state.training.add_rule(
        phrase=payload.phrase,
        action_prompt=payload.action_prompt,
        reply=payload.reply,
    )
    return {"success": True, "rule": rule}


@router.delete("/training/rule/{rule_id}")
def delete_training_rule(rule_id: str, request: Request) -> dict[str, object]:
    ok = request.app.state.training.delete_rule(rule_id)
    return {"success": ok}


@router.post("/training/feedback")
def record_training_feedback(payload: TrainFeedbackInput, request: Request) -> dict[str, object]:
    """Record positive feedback or a user correction for future turns and JSONL export."""
    ex = request.app.state.training.add_feedback(
        user_prompt=payload.user_prompt,
        assistant_reply=payload.assistant_reply,
        rating=payload.rating,
        correction=payload.correction,
    )
    return {"success": True, "example": ex}


@router.delete("/training/example/{example_id}")
def delete_training_example(example_id: str, request: Request) -> dict[str, object]:
    ok = request.app.state.training.delete_example(example_id)
    return {"success": ok}


@router.post("/training/scan")
def scan_and_train_laptop(request: Request) -> dict[str, object]:
    """Index installed apps, saved contacts, desktop items, and drives into JARVIS training context."""
    profile = request.app.state.training.scan_laptop_profile(request.app.state.system_tools)
    return {"success": True, "pc_profile": profile}


@router.get("/training/export")
def export_training_dataset(request: Request) -> dict[str, object]:
    """Export all learned rules, corrections, and chat history as OpenAI/Groq-compatible JSONL."""
    jsonl = request.app.state.training.export_jsonl(memory_store=request.app.state.memory)
    lines = len([ln for ln in jsonl.splitlines() if ln.strip()])
    return {"filename": "jarvis_training_dataset.jsonl", "lines": lines, "jsonl": jsonl}


@router.post("/clear-memory", response_model=ClearMemoryResponse)
def clear_memory(request: Request, payload: ClearMemoryRequest | None = None) -> ClearMemoryResponse:
    """Clear conversation memory for one session or all sessions."""
    memory = request.app.state.memory
    session_id = payload.session_id if payload else None
    cleared = memory.clear_session(session_id=session_id)
    msg = (
        f"Cleared session '{session_id}'."
        if session_id
        else f"Cleared all {cleared} conversation session(s)."
    )
    return ClearMemoryResponse(success=True, message=msg, cleared_sessions=cleared)


@router.get("/history", response_model=list[HistorySessionSummary])
def list_history(request: Request) -> list[HistorySessionSummary]:
    """List saved conversation sessions for the UI sidebar."""
    memory = request.app.state.memory
    return [HistorySessionSummary(**item) for item in memory.list_sessions()]


@router.get("/history/{session_id}", response_model=HistorySessionDetail)
def get_history_session(session_id: str, request: Request) -> HistorySessionDetail:
    """Fetch messages for a specific conversation session."""
    memory = request.app.state.memory
    session = memory.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return HistorySessionDetail(
        session_id=session["session_id"],
        title=session["title"],
        messages=session["messages"],
    )
