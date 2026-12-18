"""Unit and route tests for JARVIS backend."""

from __future__ import annotations

from types import SimpleNamespace

from groq import NotFoundError

from app.ai.groq_client import GroqClient
from app.ai.intent_parser import parse_intent
from app.api.routes import (
    cancel_message,
    capabilities,
    chat,
    clear_memory,
    create_automation,
    create_note,
    create_todo,
    delete_automation,
    delete_contact,
    delete_training_rule,
    edit_contact,
    export_training_dataset,
    get_contacts,
    get_history_session,
    get_permissions,
    get_productivity,
    get_training_summary,
    health,
    laptop_telemetry,
    list_alarms,
    list_automations,
    list_history,
    list_messages,
    remove_note,
    remove_todo,
    record_training_feedback,
    root,
    run_automation,
    save_contact,
    scan_and_train_laptop,
    select_model,
    toggle_automation,
    toggle_todo,
    update_permissions,
    voice_status,
)
from app.automation.alarm_scheduler import parse_alarm_time
from app.automation.app_launcher import AppLauncher, StartAppEntry
from app.config import Settings
from app.main import create_app
from app.memory.memory_store import MemoryStore
from app.models.schemas import (
    AutomationInput,
    ChatRequest,
    ClearMemoryRequest,
    ContactInput,
    ContactUpdateInput,
    ModelSelectInput,
    NoteInput,
    PermissionsConfig,
    TodoInput,
    TrainFeedbackInput,
)


class _FakeCompletions:
    def __init__(
        self,
        fail_models: set[str] | None = None,
        reply: str = "Online and ready, sir.",
        scripted_responses: list[SimpleNamespace] | None = None,
    ) -> None:
        self.fail_models = fail_models or set()
        self.reply = reply
        self.scripted_responses = list(scripted_responses or [])
        self.calls: list[tuple[str, list[dict[str, object]]]] = []

    def create(self, model: str, messages: list[dict[str, object]], **_: object) -> SimpleNamespace:
        self.calls.append((model, messages))
        if model in self.fail_models:
            raise NotFoundError(
                message=f"The model `{model}` does not exist or you do not have access to it.",
                response=SimpleNamespace(status_code=404, headers={}, request=None),
                body={"error": {"code": "model_not_found"}},
            )
        if self.scripted_responses:
            return self.scripted_responses.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.reply, tool_calls=None))]
        )


class _FakeModels:
    def __init__(self, ids: list[str]) -> None:
        self._ids = ids

    def list(self) -> SimpleNamespace:
        return SimpleNamespace(data=[SimpleNamespace(id=mid) for mid in self._ids])


class _FakeGroqSDK:
    def __init__(
        self,
        available_models: list[str],
        fail_models: set[str] | None = None,
        reply: str = "Online and ready, sir.",
        scripted_responses: list[SimpleNamespace] | None = None,
    ) -> None:
        self.models = _FakeModels(available_models)
        self.chat = SimpleNamespace(
            completions=_FakeCompletions(
                fail_models=fail_models,
                reply=reply,
                scripted_responses=scripted_responses,
            )
        )


def _make_request(tmp_path, sdk=None, api_key: str = "test-key") -> SimpleNamespace:
    settings = Settings(groq_api_key=api_key, groq_model="llama-3.3-70b-versatile", data_dir=tmp_path)
    memory = MemoryStore(data_dir=tmp_path)
    groq_client = GroqClient(settings=settings, client=sdk)
    app = create_app(
        settings=settings,
        groq_client=groq_client,
        memory=memory,
        start_alarm_thread=False,
    )
    app.state.executor.app_launcher = AppLauncher(
        catalog_provider=lambda: [
            StartAppEntry(name="WhatsApp", app_id="5319275A.WhatsAppDesktop!App"),
            StartAppEntry(name="File Explorer", app_id="Microsoft.Windows.Explorer"),
            StartAppEntry(name="Visual Studio Code", app_id="Microsoft.VSCode"),
            StartAppEntry(name="Camera", app_id="Microsoft.WindowsCamera!App"),
        ]
    )
    return SimpleNamespace(app=app)


def test_health_and_root(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))
    root_res = root(req)
    assert root_res["status"] == "online"

    health_res = health(req)
    assert health_res.status == "ok"
    assert health_res.groq_configured is True


def test_groq_404_auto_fallback(tmp_path) -> None:
    fake_sdk = _FakeGroqSDK(
        available_models=["whisper-large-v3", "llama-3.1-8b-instant"],
        fail_models={"llama-3.3-70b-versatile"},
        reply="Recovered cleanly on fallback model, sir.",
    )
    req = _make_request(tmp_path, sdk=fake_sdk)

    res = chat(ChatRequest(message="Hello JARVIS", session_id="s1"), req)
    assert res.success is True
    assert res.model == "llama-3.1-8b-instant"
    assert "Recovered cleanly" in res.reply


def test_intent_parser_and_command_execution(tmp_path) -> None:
    assert parse_intent("Open YouTube and search Python tutorials").intent == "youtube_search"
    assert parse_intent("YouTube par Naruto AMV search karo").intent == "youtube_search"
    assert parse_intent("Open calculator").params["app"] == "calculator"
    assert parse_intent("open whats app").params["app"] == "whatsapp"
    assert parse_intent("open whatss app").params["app"] == "whatsapp"
    assert parse_intent("whatsapp kholo").params["app"] == "whatsapp"
    assert parse_intent("open file explorer").params["app"] == "file explorer"
    assert parse_intent("open whatsapp web").intent == "open_website"
    assert parse_intent("open source AI what is it?").intent == "chat"
    assert parse_intent("My favorite language is Python").intent == "remember_preference"

    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))

    wa_res = chat(
        ChatRequest(message="open whatss app", session_id="cmd1", execute_actions=False),
        req,
    )
    assert wa_res.intent == "open_app"
    assert wa_res.actions[0].target == "WhatsApp"

    fe_res = chat(
        ChatRequest(message="open file explorer", session_id="cmd1", execute_actions=False),
        req,
    )
    assert fe_res.intent == "open_app"
    assert fe_res.actions[0].target == "File Explorer"

    yt_res = chat(
        ChatRequest(message="Open YouTube and search FastAPI", session_id="cmd1", execute_actions=False),
        req,
    )
    assert yt_res.intent == "youtube_search"
    assert yt_res.actions[0].url == "https://www.youtube.com/results?search_query=FastAPI"

    chat(ChatRequest(message="My favorite programming language is Python", session_id="cmd1"), req)
    recall_res = chat(ChatRequest(message="What is my favorite programming language?", session_id="cmd1"), req)
    assert "Python" in recall_res.reply


def test_history_and_clear_memory(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))

    chat(ChatRequest(message="What time is it?", session_id="sess-a"), req)
    history = list_history(req)
    assert len(history) == 1
    assert history[0].session_id == "sess-a"

    detail = get_history_session("sess-a", req)
    assert len(detail.messages) == 2

    clear_res = clear_memory(req, ClearMemoryRequest(session_id="sess-a"))
    assert clear_res.cleared_sessions == 1
    assert list_history(req) == []


def test_agent_multistep_tool_execution_and_safety(tmp_path) -> None:
    assert parse_intent("Open File Explorer and take a screenshot").intent == "chat"

    target_folder = tmp_path / "jarvis_notes"
    target_file = target_folder / "todo.txt"
    scripted = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="",
                        tool_calls=[
                            SimpleNamespace(
                                id="tc_1",
                                function=SimpleNamespace(
                                    name="create_folder",
                                    arguments=f'{{"path": "{str(target_folder).replace(chr(92), chr(92)*2)}"}}',
                                ),
                            ),
                            SimpleNamespace(
                                id="tc_2",
                                function=SimpleNamespace(
                                    name="write_text_file",
                                    arguments=f'{{"path": "{str(target_file).replace(chr(92), chr(92)*2)}", "content": "Build JARVIS"}}',
                                ),
                            ),
                        ],
                    )
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="Created jarvis_notes and saved todo.txt, sir.",
                        tool_calls=None,
                    )
                )
            ]
        ),
    ]
    req = _make_request(
        tmp_path,
        sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"], scripted_responses=scripted),
    )

    res = chat(ChatRequest(message="Create a jarvis_notes folder and write todo.txt", session_id="agent1"), req)
    assert res.success is True
    assert res.intent == "agent_task"
    assert len(res.actions) == 2
    assert target_file.read_text(encoding="utf-8") == "Build JARVIS"

    # Safety guards block destructive PowerShell and protected system processes
    tools = req.app.state.system_tools
    blocked_ps, blocked_action = tools.run_powershell("Remove-Item C:\\Windows\\System32 -Recurse", reason="test")
    assert blocked_ps["ok"] is False
    assert blocked_action.status == "skipped"

    blocked_proc, proc_action = tools.close_application("lsass")
    assert blocked_proc["ok"] is False
    assert proc_action.status == "skipped"


def test_alarm_scheduler_and_time_parsing(tmp_path) -> None:
    from datetime import datetime

    ref = datetime(2026, 12, 17, 12, 0, 0)
    assert parse_alarm_time("tomorrow 7am", now=ref) == datetime(2026, 12, 18, 7, 0, 0)
    assert parse_alarm_time("in 15 minutes", now=ref) == datetime(2026, 12, 17, 12, 15, 0)

    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))
    tools = req.app.state.system_tools

    res, action = tools.set_alarm("tomorrow 7am", label="Wake up", kind="alarm")
    assert res["ok"] is True
    assert action.status == "executed"

    alarms_resp = list_alarms(req)
    assert alarms_resp["count"] == 1
    assert alarms_resp["alarms"][0]["label"] == "Wake up"

    cancel_res, cancel_action = tools.cancel_alarm("Wake up")
    assert cancel_res["ok"] is True
    assert cancel_action.status == "executed"
    assert list_alarms(req)["count"] == 0


def test_messaging_contacts_draft_and_confirmation(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))
    tools = req.app.state.system_tools

    # Direct WhatsApp send by contact name works without requiring saved phone number
    direct_res, direct_act = tools.send_message_direct("Didu", "Diduuuuuu 💫🤍", execute=False)
    assert direct_res["ok"] is True
    assert direct_res["draft"]["mode"] == "whatsapp_name"
    assert direct_res["draft"]["recipient_name"] == "Didu"
    assert direct_act.status == "planned"

    # Unknown email contact still asks for email address instead of guessing
    missing_res, missing_act = tools.prepare_message("Rahul", "See you at 5", channel="email")
    assert missing_res["ok"] is False
    assert missing_res["needs_contact_info"] is True
    assert missing_act.status == "failed"

    # Save contact via route and prepare WhatsApp draft
    save_contact(ContactInput(name="Rahul", phone="+91 98765-43210"), req)
    assert get_contacts(req)["count"] == 1

    draft_res, draft_act = tools.prepare_message("Rahul", "I'll be there in 10 minutes")
    assert draft_res["ok"] is True
    assert draft_act.status == "planned"
    assert draft_act.draft_id is not None
    assert "wa.me/919876543210" in (draft_act.url or "")

    # Dry-run confirm keeps safety check verified without launching desktop UI in test
    conf_res, conf_act = tools.confirm_send_message(draft_act.draft_id, execute=False)
    assert conf_res["ok"] is True
    assert conf_act.status == "planned"

    # Cancel draft via route
    cancelled = cancel_message(draft_act.draft_id, req)
    assert cancelled.success is True
    assert list_messages(req)["messages"][0]["status"] == "cancelled"

    # File move/copy works in user space and protected paths are still guarded
    src = tmp_path / "sample.txt"
    dst = tmp_path / "copied.txt"
    src.write_text("hello", encoding="utf-8")
    cp_res, cp_act = tools.move_or_copy_path(str(src), str(dst), move=False)
    assert cp_res["ok"] is True
    assert cp_act.status == "executed"
    assert dst.read_text(encoding="utf-8") == "hello"

    # WhatsApp chat clear/delete dry-run and validation
    wa_plan, wa_plan_act = tools.manage_whatsapp_chat("Hyphen", action="clear", execute=False)
    assert wa_plan["ok"] is True
    assert wa_plan_act.status == "planned"
    wa_bad, wa_bad_act = tools.manage_whatsapp_chat("Hyphen", action="invalid", execute=False)
    assert wa_bad["ok"] is False
    assert wa_bad_act.status == "failed"

    # Full Contacts CRUD: edit & delete
    edited = edit_contact("Rahul", ContactUpdateInput(new_name="Rahul Sharma", phone="+91 90000 11111"), req)
    assert edited["contact"]["name"] == "Rahul Sharma"
    assert edited["contact"]["phone"] == "+919000011111"

    deleted = delete_contact("Rahul Sharma", req)
    assert deleted["deleted"]["name"] == "Rahul Sharma"
    assert get_contacts(req)["count"] == 0

    # WhatsApp feature suite dry-run checks
    for wa_act in ("voice_call", "video_call", "delete_message", "pin_chat", "mute_chat", "archive_chat", "open_section", "send_file"):
        res_wa, act_wa = tools.whatsapp_action(wa_act, target="Didu", extra="Desktop/test.txt", execute=False)
        assert res_wa["ok"] is True
        assert act_wa.status == "planned"


def test_vision_and_productivity_tools(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))
    tools = req.app.state.system_tools

    caps = capabilities(req)
    assert caps["vision"]["enabled"] is True

    scr_res, scr_act = tools.analyze_screen(execute=False)
    assert scr_res["ok"] is True
    assert scr_act.status == "planned"

    note_resp = create_note(NoteInput(title="FastAPI", content="Finish JARVIS docs"), req)
    note_id = note_resp["note"]["id"]
    todo_resp = create_todo(TodoInput(task="Test voice mode"), req)
    todo_id = todo_resp["todo"]["id"]

    prod = get_productivity(req)
    assert len(prod["notes"]) == 1
    assert len(prod["todos"]) == 1

    toggled = toggle_todo(todo_id, req)
    assert toggled["todo"]["done"] is True

    assert remove_note(note_id, req)["removed"] == 1
    assert remove_todo(todo_id, req)["removed"] == 1


def test_autonomous_scheduled_routines(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))

    created = create_automation(
        AutomationInput(
            name="Time Briefing",
            prompt="What time is it?",
            schedule_type="daily_time",
            daily_time="8am",
        ),
        req,
    )
    rule_id = created["automation"]["id"]
    assert created["automation"]["daily_time"] == "08:00"
    assert list_automations(req)["count"] == 1

    ran = run_automation(rule_id, req)
    assert ran["automation"]["last_status"] == "ok"
    assert "sir" in ran["automation"]["last_reply"].lower()

    paused = toggle_automation(rule_id, req)
    assert paused["automation"]["enabled"] is False

    deleted = delete_automation(rule_id, req)
    assert deleted["success"] is True
    assert list_automations(req)["count"] == 0


def test_laptop_controls_and_telemetry(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))
    tools = req.app.state.system_tools

    # Live telemetry call via route
    tel = laptop_telemetry(req)
    assert tel["ok"] is True
    assert "ram_total_gb" in tel
    assert isinstance(tel["top_processes"], list)

    # Dry-run checks for new laptop control methods
    s_res, s_act = tools.open_windows_setting("bluetooth", execute=False)
    assert s_res["ok"] is True
    assert s_act.status == "planned"

    bad_res, bad_act = tools.open_windows_setting("unknown_panel", execute=False)
    assert bad_res["ok"] is False
    assert bad_act.status == "failed"

    m_res, m_act = tools.mouse_control("click", x=100, y=200, execute=False)
    assert m_res["ok"] is True
    assert m_act.status == "planned"

    ui_res, ui_act = tools.click_ui_element("Settings", "Save", execute=False)
    assert ui_res["ok"] is True
    assert ui_act.status == "planned"

    wg_res, wg_act = tools.winget_packages("install", "Git.Git", execute=False)
    assert wg_res["ok"] is True
    assert wg_act.status == "planned"

    rb_res, rb_act = tools.empty_recycle_bin(execute=False)
    assert rb_res["ok"] is True
    assert rb_act.status == "planned"

    # Subprocess timeout/missing executable handling must never crash routes
    from app.automation.laptop_controls import _run_cmd

    rc, _out, err = _run_cmd(["nonexistent_jarvis_cmd_xyz"], timeout=1)
    assert rc == -1
    assert err != ""


def test_fast_local_shortcuts_and_model_switching(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]))

    # Instant zero-LLM local command shortcuts
    for prompt, expected_intent in (
        ("mute", "media_control"),
        ("volume up", "media_control"),
        ("brightness 75", "set_brightness"),
        ("take screenshot", "take_screenshot"),
        ("open bluetooth settings", "open_setting"),
        ("check my pc cpu, ram, and disk space", "system_status"),
        ("close notepad", "close_app"),
        ("empty recycle bin", "empty_recycle_bin"),
        ("lock pc", "lock_pc"),
    ):
        parsed = parse_intent(prompt)
        assert parsed.intent == expected_intent

    fast_res = chat(ChatRequest(message="mute", session_id="fast-1", execute_actions=False), req)
    assert fast_res.success is True
    assert fast_res.model == "local-command-engine"
    assert isinstance(fast_res.latency_ms, int)
    assert fast_res.actions[0].status == "planned"

    # Runtime model switching
    switched = select_model(ModelSelectInput(model="llama-3.1-8b-instant"), req)
    assert switched["success"] is True
    assert switched["active_model"] == "llama-3.1-8b-instant"
    assert health(req).active_model == "llama-3.1-8b-instant"


def test_full_computer_access_tools_and_permissions(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))
    tools = req.app.state.system_tools

    # All permissions default ON
    perms = get_permissions(req)["permissions"]
    assert all(perms.values()) is True

    # Toggle a permission off and confirm enforcement, then restore
    update_permissions(PermissionsConfig(shell_access=False), req)
    denied_res, denied_act = tools.run_powershell("Write-Output 'hi'", reason="test")
    assert denied_res["ok"] is False
    assert denied_act.status == "skipped"
    update_permissions(PermissionsConfig(shell_access=True), req)

    # Archive zip + unzip + path info + rename across tmp_path
    src_dir = tmp_path / "pack"
    src_dir.mkdir()
    sample_file = src_dir / "hello.txt"
    sample_file.write_text("jarvis-data", encoding="utf-8")

    info_res, info_act = tools.path_info_or_rename("info", str(sample_file))
    assert info_res["ok"] is True
    assert info_res["info"]["size_bytes"] == 11
    assert "sha256" in info_res["info"]

    zip_path = tmp_path / "pack.zip"
    zip_res, _ = tools.archive_files("zip", str(src_dir), str(zip_path))
    assert zip_res["ok"] is True
    assert zip_path.exists()

    unzip_dir = tmp_path / "extracted"
    unzip_res, _ = tools.archive_files("unzip", str(zip_path), str(unzip_dir))
    assert unzip_res["ok"] is True
    assert (unzip_dir / "hello.txt").read_text(encoding="utf-8") == "jarvis-data"

    # Rename
    ren_res, _ = tools.path_info_or_rename("rename", str(sample_file), new_name="renamed.txt")
    assert ren_res["ok"] is True
    assert (src_dir / "renamed.txt").exists()

    # Env list + dry-run elevated PowerShell + safety check on destructive command
    env_res, _ = tools.manage_startup_and_env("list_env", name="PATH")
    assert env_res["ok"] is True

    uac_res, uac_act = tools.run_elevated_powershell("Get-Service", reason="Check services", execute=False)
    assert uac_res["ok"] is True
    assert uac_act.status == "planned"

    blk_uac, blk_act = tools.run_elevated_powershell("Remove-Item C:\\Windows\\System32", reason="bad")
    assert blk_uac["ok"] is False
    assert blk_act.status == "skipped"

    assert parse_intent("turn on bluetooth").intent == "device_control"


def test_background_voice_and_vision_metrics(tmp_path) -> None:
    from app.voice.speech_service import _extract_wake_command

    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))
    v_stat = voice_status(req)
    assert v_stat["supported"] is True
    assert v_stat["running"] is False

    assert _extract_wake_command("Hey Jarvis open calculator") == "open calculator"
    assert _extract_wake_command("jarvis mute") == "mute"
    assert _extract_wake_command("just talking normally") is None

    caps = capabilities(req)
    assert "visual" in caps["vision"]["note"].lower()
    assert caps["voice"]["wake_word_enabled"] is True

    # Dynamic tool pruning keeps token footprint low
    from app.ai.agent import TOOL_DEFINITIONS, _select_tools_for_message

    minimal_tools = _select_tools_for_message("Say hello in 5 words")
    assert len(minimal_tools) < len(TOOL_DEFINITIONS)
    svc_tools = _select_tools_for_message("List running audio services and bluetooth devices")
    svc_names = {t["function"]["name"] for t in svc_tools}
    assert {"manage_services", "manage_devices"}.issubset(svc_names)


def test_adaptive_training_and_pc_scan(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["llama-3.3-70b-versatile"]))

    # Inline training in chat
    teach_res = chat(
        ChatRequest(message="When I say study mode, open Visual Studio Code", session_id="tr1", execute_actions=False),
        req,
    )
    assert teach_res.intent == "train_rule"
    assert teach_res.model == "trained-rule-engine"

    # Using the taught shortcut executes immediately locally
    trigger_res = chat(
        ChatRequest(message="study mode", session_id="tr1", execute_actions=False),
        req,
    )
    assert trigger_res.intent == "open_app"
    assert trigger_res.model == "trained-rule-engine"
    assert trigger_res.actions[0].target == "Visual Studio Code"

    # Scan PC profile + feedback + JSONL export
    scan_res = scan_and_train_laptop(req)
    assert scan_res["success"] is True
    assert scan_res["pc_profile"]["installed_app_count"] >= 4

    fb_res = record_training_feedback(
        TrainFeedbackInput(
            user_prompt="ping test",
            assistant_reply="All systems online, sir.",
            rating="good",
        ),
        req,
    )
    assert fb_res["success"] is True

    summary = get_training_summary(req)
    assert summary["stats"]["rules_count"] == 1
    assert summary["stats"]["examples_count"] == 1

    exported = export_training_dataset(req)
    assert exported["lines"] >= 2
    assert '"role": "assistant"' in exported["jsonl"]

    rule_id = summary["rules"][0]["id"]
    assert delete_training_rule(rule_id, req)["success"] is True


def test_extra_windows_utility_functions(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["openai/gpt-oss-20b"]))
    tools = req.app.state.system_tools

    # Math, percentages, and unit conversions (instant local execution)
    m_res = chat(ChatRequest(message="18% of 2450", session_id="util1"), req)
    assert m_res.intent == "calculate"
    assert "441" in m_res.reply

    u_res = chat(ChatRequest(message="37 c to f", session_id="util1"), req)
    assert u_res.intent == "calculate"
    assert "98.6" in u_res.reply

    # Fast local shortcuts for new utilities
    for cmd, exp_intent in (
        ("dark mode", "theme_mode"),
        ("clean temp files", "temp_cleanup"),
        ("flush dns", "flush_dns"),
        ("show desktop", "window_layout"),
        ("generate password", "gen_password"),
    ):
        assert parse_intent(cmd).intent == exp_intent

    # Direct tool dry-run & safe checks
    assert tools.window_layout_control("maximize", execute=False)[1].status == "planned"
    assert tools.toggle_dark_mode("dark", execute=False)[1].status == "planned"
    assert tools.power_plan_control("high_performance", execute=False)[1].status == "planned"
    assert tools.network_diagnostics("flush_dns", execute=False)[1].status == "planned"
    assert tools.cleanup_temp_files(execute=False)[1].status == "planned"
    assert tools.notify_and_speak("JARVIS", "Check done", execute=False)[1].status == "planned"

    pw_res, pw_act = tools.generate_password_or_pin(length=14, copy_to_clipboard=False, execute=True)
    assert pw_res["ok"] is True
    assert len(pw_res["value"]) == 14
    assert pw_act.status == "executed"


def test_stark_iron_man_protocols(tmp_path) -> None:
    req = _make_request(tmp_path, sdk=_FakeGroqSDK(["openai/gpt-oss-20b"]))

    wake = chat(ChatRequest(message="Are you up?", session_id="stark1", execute_actions=False), req)
    assert wake.intent == "stark_briefing"
    assert "sir" in wake.reply.lower()
    assert "nominal" in wake.reply.lower()

    brief = chat(ChatRequest(message="Morning briefing", session_id="stark1", execute_actions=False), req)
    assert brief.intent == "stark_briefing"
    assert "core diagnostics" in brief.reply.lower()

    clean = chat(ChatRequest(message="Clean slate protocol", session_id="stark1", execute_actions=False), req)
    assert clean.intent == "protocol_clean_slate"
    assert len(clean.actions) == 2

    work = chat(ChatRequest(message="Suit up", session_id="stark1", execute_actions=False), req)
    assert work.intent == "protocol_workshop"
    assert "workshop systems primed" in work.reply.lower()
