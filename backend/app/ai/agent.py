"""Autonomous multi-step Groq tool-calling agent for JARVIS PC control."""

from __future__ import annotations

import concurrent.futures
import json
from dataclasses import dataclass, field
from typing import Any

from groq import NotFoundError

from app.ai.groq_client import GroqClient
from app.automation.system_tools import SystemTools
from app.memory.memory_store import MemoryStore
from app.models.schemas import ActionResult

MAX_AGENT_STEPS = 12

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "open_application",
            "description": "Open any installed Windows desktop or Store application (e.g. WhatsApp, VS Code, Calculator, Chrome, Spotify, File Explorer, Settings).",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "Name of the application to launch."}
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_application",
            "description": "Close a running user application or process by name (e.g. Notepad, Chrome, Calculator).",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "Name of the application to close."}
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_url",
            "description": "Open a website or URL in the default browser (e.g. github.com, gmail, youtube).",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Site name, domain, or full URL."}
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_youtube",
            "description": "Open YouTube and search for a query.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "YouTube search query."}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_google",
            "description": "Open Google and search for a query.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Google search query."}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "List files and folders inside a directory (supports Desktop, Documents, Downloads, Pictures, Home, or full path).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Folder alias or path (default: desktop)."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_folder",
            "description": "Create a new folder on the PC (supports Desktop, Documents, Downloads, or full path).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Folder path, e.g. 'Desktop/MyProject'."}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_text_file",
            "description": "Create or write a text file on the PC (supports Desktop, Documents, Downloads, or full path).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path, e.g. 'Desktop/notes.txt'."},
                    "content": {"type": "string", "description": "Text content to write."},
                    "append": {"type": "boolean", "description": "Append instead of overwriting (default false)."},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_text_file",
            "description": "Read contents of a text file on the PC.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to read."}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_files",
            "description": "Search Desktop, Documents, Downloads, OneDrive, any drive path like 'D:', or pass folder='all' to search across ALL connected PC drives.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filename keyword or pattern like '*.pdf'."},
                    "folder": {"type": "string", "description": "Folder alias ('home', 'all', 'desktop', 'D:', or full path)."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "take_screenshot",
            "description": "Capture a screenshot of the current computer screen and save it as a PNG.",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "description": "Optional PNG filename."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_status",
            "description": "Get current PC CPU usage, RAM free/total, C: drive space, battery percentage, and date/time.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "media_control",
            "description": "Control PC audio volume or media playback: volume_up, volume_down, mute, play_pause, next_track, prev_track.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["volume_up", "volume_down", "mute", "play_pause", "next_track", "prev_track"],
                    },
                    "steps": {"type": "integer", "description": "Number of volume steps (1-10, default 2)."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_alarm",
            "description": "Set an alarm, timer, or reminder for a specific time or duration (e.g. 'tomorrow 7am', '7:30 pm', 'in 10 minutes'). Runs without admin privileges and plays Windows alarm sound + notification.",
            "parameters": {
                "type": "object",
                "properties": {
                    "time_expression": {
                        "type": "string",
                        "description": "Target time or relative delay, e.g. 'tomorrow 7am', '07:00', 'in 15 minutes', or ISO datetime.",
                    },
                    "label": {"type": "string", "description": "Short label or reminder note."},
                    "kind": {"type": "string", "enum": ["alarm", "timer", "reminder"]},
                },
                "required": ["time_expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_alarms",
            "description": "List currently scheduled alarms, timers, and reminders.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_alarm",
            "description": "Cancel a scheduled alarm, timer, or reminder by ID, label keyword, or 'all'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "alarm_id_or_label": {"type": "string"}
                },
                "required": ["alarm_id_or_label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_contact",
            "description": "Save or update a contact (name, phone number with country code like +91..., and/or email) for automated messaging.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "phone": {"type": "string", "description": "Phone number with country code, e.g. +919876543210."},
                    "email": {"type": "string", "description": "Optional email address."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_contacts",
            "description": "List all saved contacts for messaging.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_path",
            "description": "Open any file, folder, or drive on the laptop (e.g. 'D:\\', 'Desktop\\resume.pdf', 'Downloads').",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_or_copy_path",
            "description": "Move, rename, or copy a file or folder on the laptop.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "destination": {"type": "string"},
                    "move": {"type": "boolean", "description": "True to move/rename, False to copy (default true)."},
                },
                "required": ["source", "destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_to_recycle_bin",
            "description": "Move a user file or folder safely to the Windows Recycle Bin.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_open_windows",
            "description": "List currently open application windows and their titles.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "focus_window",
            "description": "Bring an open application window to the foreground by partial title.",
            "parameters": {
                "type": "object",
                "properties": {"title_query": {"type": "string"}},
                "required": ["title_query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_or_hotkey",
            "description": "Type/paste Unicode text (including emojis/Hindi) into the active window or press a Windows shortcut (^c, ^v, ^s, %{TAB}, {ENTER}).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Optional text to paste into the focused window."},
                    "hotkey": {"type": "string", "description": "Optional SendKeys hotkey sequence."},
                    "press_enter": {"type": "boolean", "description": "Press Enter after typing/hotkey."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clipboard_action",
            "description": "Read or set the Windows clipboard text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["get", "set"]},
                    "text": {"type": "string", "description": "Text to put in clipboard when action='set'."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_brightness",
            "description": "Set laptop screen brightness percentage (0-100).",
            "parameters": {
                "type": "object",
                "properties": {"level": {"type": "integer"}},
                "required": ["level"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "power_control",
            "description": "Execute PC power action ONLY when explicitly requested: lock, sleep, restart, shutdown.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["lock", "sleep", "restart", "shutdown"]}
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_message",
            "description": "Send a WhatsApp or Email message directly to ANY contact name (e.g. 'Didu', 'Mom', 'Rahul'), phone number, or email. Searches WhatsApp Desktop directly by contact name if no phone number is saved.",
            "parameters": {
                "type": "object",
                "properties": {
                    "recipient": {"type": "string", "description": "Contact name (e.g. 'Didu'), phone number, or email."},
                    "message": {"type": "string", "description": "Exact message text to send (supports emojis and Unicode)."},
                    "channel": {"type": "string", "enum": ["whatsapp", "email"]},
                    "subject": {"type": "string", "description": "Optional email subject."},
                    "contact_target": {"type": "string", "description": "Optional explicit phone/email if provided."},
                },
                "required": ["recipient", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_contact",
            "description": "Edit/rename a saved contact or change their phone number or email address.",
            "parameters": {
                "type": "object",
                "properties": {
                    "current_name": {"type": "string", "description": "Existing contact name to update."},
                    "new_name": {"type": "string", "description": "Optional new name."},
                    "phone": {"type": "string", "description": "Optional new phone number."},
                    "email": {"type": "string", "description": "Optional new email address."},
                },
                "required": ["current_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_contact",
            "description": "Delete a saved contact from JARVIS contacts by name or phone number.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name_or_phone": {"type": "string"}
                },
                "required": ["name_or_phone"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "whatsapp_action",
            "description": (
                "Perform any WhatsApp Desktop action: open_chat, voice_call, video_call, contact_info, "
                "delete_message (delete a specific or latest sent message), clear_chat, delete_chat, "
                "mute_chat, pin_chat, archive_chat, mark_unread, block_contact, close_chat, "
                "open_section (Chats/Calls/Status/Channels/Communities/Archived/Unread/Favourites), "
                "or send_file (attach and send a local file)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "open_chat",
                            "voice_call",
                            "video_call",
                            "contact_info",
                            "delete_message",
                            "clear_chat",
                            "delete_chat",
                            "mute_chat",
                            "pin_chat",
                            "archive_chat",
                            "mark_unread",
                            "block_contact",
                            "close_chat",
                            "open_section",
                            "send_file",
                        ],
                    },
                    "target": {"type": "string", "description": "Contact name, phone number, or section name (e.g. 'Calls', 'Status', 'Unread')."},
                    "extra": {"type": "string", "description": "File path when action='send_file', or optional message text snippet when action='delete_message'."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "whatsapp_manage_chat",
            "description": "Clear chat history or delete a WhatsApp conversation by contact name in WhatsApp Desktop.",
            "parameters": {
                "type": "object",
                "properties": {
                    "contact_name": {"type": "string", "description": "Contact or chat name in WhatsApp (e.g. 'Hyphen')."},
                    "action": {
                        "type": "string",
                        "enum": ["clear", "delete"],
                        "description": "'clear' deletes messages/history inside the chat; 'delete' removes the chat thread.",
                    },
                },
                "required": ["contact_name", "action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_message",
            "description": "Prepare a WhatsApp or Email message draft awaiting explicit user confirmation. NEVER sends immediately.",
            "parameters": {
                "type": "object",
                "properties": {
                    "recipient": {"type": "string", "description": "Contact name, phone number, or email address."},
                    "message": {"type": "string", "description": "Exact message text to send."},
                    "channel": {"type": "string", "enum": ["whatsapp", "email"]},
                    "subject": {"type": "string", "description": "Optional email subject line."},
                    "contact_target": {"type": "string", "description": "Optional explicit phone number or email if not saved in contacts."},
                },
                "required": ["recipient", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "confirm_send_message",
            "description": "Send a previously prepared pending message draft ONLY AFTER the user explicitly confirmed in a separate message.",
            "parameters": {
                "type": "object",
                "properties": {
                    "draft_id": {"type": "string", "description": "Optional draft ID (defaults to latest pending draft)."},
                    "auto_submit": {"type": "boolean", "description": "Whether to auto-press Enter after opening WhatsApp Desktop (default true)."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_pending_message",
            "description": "Cancel a pending message draft.",
            "parameters": {
                "type": "object",
                "properties": {
                    "draft_id": {"type": "string"}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_screen",
            "description": "Vision tool: capture the current laptop screen (or inspect an image file) and return Windows WinRT OCR text, bitmap resolution/theme visuals, clickable UI element coordinates, and multimodal AI image description when available.",
            "parameters": {
                "type": "object",
                "properties": {
                    "image_path": {"type": "string", "description": "Optional image path (e.g. 'Desktop/error.png'). Leave empty to inspect the live screen."},
                    "question": {"type": "string", "description": "Optional visual question about what to look for on screen or in the image."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get live weather conditions (temperature, humidity, wind, forecast) for any city or current location.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "Optional city name (e.g. 'Pune', 'Mumbai', 'Delhi')."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_webpage",
            "description": "Fetch and read text content from any public URL so you can summarize or answer questions about a webpage.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_network_info",
            "description": "Check laptop Wi-Fi SSID and active IPv4 network addresses.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_notes",
            "description": "Add, list, or delete personal notes saved in JARVIS.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["add", "list", "delete"]},
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "id_or_title": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_todos",
            "description": "Add, list, complete, or delete tasks on the user's to-do list.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["add", "list", "complete", "delete"]},
                    "task": {"type": "string"},
                    "due": {"type": "string"},
                    "id_or_task": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_processes",
            "description": "List top running Windows processes sorted by RAM or CPU usage to see what is slowing down the laptop.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sort_by": {"type": "string", "enum": ["memory", "cpu"]},
                    "limit": {"type": "integer"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_windows_setting",
            "description": "Open a specific Windows Settings page directly (wifi, network, bluetooth, display, sound, battery, power, storage, updates, apps, startup, camera, microphone).",
            "parameters": {
                "type": "object",
                "properties": {"section": {"type": "string"}},
                "required": ["section"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wifi_control",
            "description": "Scan nearby Wi-Fi networks or connect to a saved Wi-Fi SSID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "connect"]},
                    "ssid": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mouse_control",
            "description": "Move, click, double-click, right-click, or scroll the laptop mouse cursor at screen coordinates.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["move", "click", "double_click", "right_click", "scroll"]},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                    "delta": {"type": "integer"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_ui_element",
            "description": "Focus any open Windows app by title and click a button, menu, tab, or link by its visible name using UI Automation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "window_title": {"type": "string"},
                    "element_name": {"type": "string"},
                },
                "required": ["window_title", "element_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "winget_packages",
            "description": "Search, list installed software, or install new Windows applications silently via winget.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["search", "list", "install"]},
                    "query": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "empty_recycle_bin",
            "description": "Empty the Windows Recycle Bin.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_automations",
            "description": "Create, list, pause, enable, run now, or delete recurring autonomous JARVIS routines (e.g. 'Check weather every day at 8am', 'Check PC status every 30 minutes').",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["create", "list", "pause", "enable", "toggle", "run_now", "delete"]},
                    "name": {"type": "string"},
                    "prompt": {"type": "string", "description": "Natural-language task JARVIS will execute automatically on schedule."},
                    "schedule_type": {"type": "string", "enum": ["interval_minutes", "daily_time"]},
                    "interval_minutes": {"type": "integer"},
                    "daily_time": {"type": "string", "description": "Daily run time like '08:00' or '8am'."},
                    "id_or_name": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_ui_elements",
            "description": "Inspect clickable buttons, text boxes, tabs, and menu items inside any open desktop window so you can control any app UI.",
            "parameters": {
                "type": "object",
                "properties": {
                    "window_title": {"type": "string", "description": "Title substring of the window (e.g. 'Settings', 'Chrome')."},
                    "limit": {"type": "integer", "description": "Max controls to return (default 35)."},
                },
                "required": ["window_title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_services",
            "description": "List Windows background services or start/stop/restart a service.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "start", "stop", "restart"]},
                    "service_name": {"type": "string", "description": "Exact Windows service name."},
                    "filter_text": {"type": "string", "description": "Optional search filter when listing."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_devices",
            "description": "List connected hardware/Bluetooth/USB/Audio/Camera/Disk devices or toggle Bluetooth radio on/off.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "bluetooth_on", "bluetooth_off"]},
                    "category": {"type": "string", "enum": ["all", "bluetooth", "usb", "audio", "camera", "display", "network", "disk"]},
                    "device_name": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "registry_control",
            "description": "Read, set, or delete Windows Registry keys/values under HKCU/HKLM.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["read", "set", "delete_value"]},
                    "key_path": {"type": "string", "description": "e.g. 'HKCU\\Software\\...'."},
                    "value_name": {"type": "string"},
                    "value_data": {"type": "string"},
                    "value_type": {"type": "string", "enum": ["REG_SZ", "REG_DWORD"]},
                },
                "required": ["action", "key_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_startup_and_env",
            "description": "View/add/remove Windows user startup apps and user environment variables.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list_startup", "add_startup", "remove_startup", "list_env", "set_env"]},
                    "name": {"type": "string"},
                    "value": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "archive_files",
            "description": "Zip a file/folder or extract a zip archive anywhere on disk.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["zip", "unzip"]},
                    "source": {"type": "string"},
                    "destination": {"type": "string"},
                },
                "required": ["action", "source", "destination"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "path_info_or_rename",
            "description": "Inspect detailed metadata/SHA-256 hash of a file/folder, or rename any file/folder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["info", "rename"]},
                    "path": {"type": "string"},
                    "new_name": {"type": "string"},
                },
                "required": ["action", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_elevated_powershell",
            "description": "Run an Administrator-elevated PowerShell command via Windows UAC prompt when admin rights are needed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["command", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_expression",
            "description": "Evaluate math arithmetic, percentages ('18% of 2450'), or unit conversions ('37 c to f', '10 km to miles').",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "window_layout_control",
            "description": "Minimize, maximize, restore, snap left/right a window, or show desktop (minimize_all).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["minimize", "maximize", "restore", "snap_left", "snap_right", "minimize_all"]},
                    "title_query": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "toggle_dark_mode",
            "description": "Switch Windows system & apps theme between Dark Mode and Light Mode.",
            "parameters": {
                "type": "object",
                "properties": {"mode": {"type": "string", "enum": ["toggle", "dark", "light"]}},
                "required": ["mode"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "power_plan_control",
            "description": "List Windows power plans or activate balanced, high_performance, or power_saver.",
            "parameters": {
                "type": "object",
                "properties": {"plan": {"type": "string", "enum": ["list", "balanced", "high_performance", "power_saver"]}},
                "required": ["plan"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "network_diagnostics",
            "description": "Run ping latency test, look up public IP, flush Windows DNS cache, or list listening TCP ports.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["ping", "public_ip", "flush_dns", "open_ports"]},
                    "target": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cleanup_temp_files",
            "description": "Clean expired temporary files in user %TEMP% to free disk space safely.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_password_or_pin",
            "description": "Generate a strong cryptographic password or numeric PIN and copy it to the Windows clipboard.",
            "parameters": {
                "type": "object",
                "properties": {
                    "length": {"type": "integer"},
                    "only_digits": {"type": "boolean"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "notify_and_speak",
            "description": "Display a Windows desktop notification alert and optionally speak the message aloud on PC speakers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "message": {"type": "string"},
                    "speak": {"type": "boolean"},
                },
                "required": ["message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_user_preference",
            "description": "Save a long-term user preference or personal fact to JARVIS memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "value": {"type": "string"},
                },
                "required": ["key", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_powershell",
            "description": "Execute a PowerShell command on the user's Windows PC for any system, file, network, or automation task not covered by the specialized tools.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "PowerShell command to run."},
                    "reason": {"type": "string", "description": "Short human-readable description of the step."},
                },
                "required": ["command", "reason"],
            },
        },
    },
]


def _allow_nullable_optionals(definitions: list[dict[str, Any]]) -> None:
    """Allow optional tool parameters to accept null when Groq emits explicit null arguments."""
    for tool in definitions:
        params = tool.get("function", {}).get("parameters", {})
        required = set(params.get("required") or [])
        for prop_name, prop_schema in (params.get("properties") or {}).items():
            if prop_name in required:
                continue
            ptype = prop_schema.get("type")
            if isinstance(ptype, str) and ptype in {"string", "integer", "boolean"}:
                prop_schema["type"] = [ptype, "null"]


_allow_nullable_optionals(TOOL_DEFINITIONS)

_TOOL_BY_NAME: dict[str, dict[str, Any]] = {t["function"]["name"]: t for t in TOOL_DEFINITIONS}
_CORE_TOOL_NAMES = {"open_application", "open_url", "get_system_status", "run_powershell"}
_DOMAIN_TOOL_GROUPS: list[tuple[tuple[str, ...], set[str]]] = [
    (
        ("close", "quit", "kill", "youtube", "google", "search", "web", "site", "url", "browser", "page", "http"),
        {"close_application", "search_youtube", "search_google", "fetch_webpage"},
    ),
    (
        ("file", "folder", "dir", "desktop", "document", "download", "picture", "drive", "find", "read", "write", "create", "save", "move", "copy", "rename", "delete", "recycle", "zip", "archive", "extract", "hash", "info", "path", "c:", "d:", "e:"),
        {"list_directory", "create_folder", "write_text_file", "read_text_file", "find_files", "open_path", "move_or_copy_path", "delete_to_recycle_bin", "empty_recycle_bin", "archive_files", "path_info_or_rename"},
    ),
    (
        ("whatsapp", "message", "msg", "send", "text", "tell", "mail", "email", "contact", "number", "phone", "call", "video", "chat", "pin", "mute", "archive", "clear", "delete", "confirm", "cancel", "yes", "no", "ok"),
        {"send_message", "prepare_message", "confirm_send_message", "cancel_pending_message", "save_contact", "list_contacts", "edit_contact", "delete_contact", "whatsapp_action", "whatsapp_manage_chat"},
    ),
    (
        ("screen", "screenshot", "capture", "ocr", "image", "photo", "picture", "see", "look", "inspect", "window", "focus", "switch", "type", "key", "hotkey", "press", "paste", "clipboard", "click", "mouse", "scroll", "button", "ui", "element"),
        {"take_screenshot", "analyze_screen", "list_open_windows", "focus_window", "type_or_hotkey", "clipboard_action", "mouse_control", "click_ui_element", "inspect_ui_elements"},
    ),
    (
        ("volume", "mute", "unmute", "music", "song", "track", "play", "pause", "bright", "power", "lock", "sleep", "restart", "shutdown", "process", "ram", "cpu", "memory", "disk", "battery", "setting", "wifi", "wi-fi", "network", "ip", "bluetooth", "device", "usb", "camera", "audio", "display", "service", "registry", "reg", "startup", "env", "install", "winget", "package", "admin", "elevat", "uac", "weather"),
        {"media_control", "set_brightness", "power_control", "list_processes", "open_windows_setting", "wifi_control", "get_network_info", "winget_packages", "manage_services", "manage_devices", "registry_control", "manage_startup_and_env", "run_elevated_powershell", "get_weather"},
    ),
    (
        ("alarm", "timer", "remind", "note", "todo", "to-do", "task", "schedule", "automate", "automation", "routine", "every", "daily", "remember", "prefer", "favorite", "favourite"),
        {"set_alarm", "list_alarms", "cancel_alarm", "manage_notes", "manage_todos", "manage_automations", "save_user_preference"},
    ),
    (
        ("calc", "math", "%", "convert", "unit", "celsius", "fahrenheit", "miles", "password", "pin", "dark", "light", "theme", "minimize", "maximize", "snap", "desktop", "power plan", "balanced", "performance", "power saver", "ping", "dns", "public ip", "port", "temp", "junk", "cleanup", "notify", "alert", "speak", "read aloud"),
        {"calculate_expression", "window_layout_control", "toggle_dark_mode", "power_plan_control", "network_diagnostics", "cleanup_temp_files", "generate_password_or_pin", "notify_and_speak"},
    ),
]


def _select_tools_for_message(user_message: str, history: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    """Select only relevant domain tool schemas + compact core tools to minimize latency & token usage."""
    recent = " ".join(m.get("content", "") for m in (history or [])[-2:])
    haystack = f"{user_message} {recent}".lower()
    chosen: set[str] = set(_CORE_TOOL_NAMES)
    for keywords, tool_names in _DOMAIN_TOOL_GROUPS:
        if any(kw in haystack for kw in keywords):
            chosen.update(tool_names)
    return [_TOOL_BY_NAME[name] for name in _TOOL_BY_NAME if name in chosen]


def _serialize_tool_output(tool_output: dict[str, Any], max_chars: int = 2200) -> str:
    serialized = json.dumps(tool_output, ensure_ascii=False)
    if len(serialized) <= max_chars:
        return serialized
    compact = dict(tool_output)
    if isinstance(compact.get("screen_text"), str):
        compact["screen_text"] = compact["screen_text"][:900]
    if isinstance(compact.get("text"), str):
        compact["text"] = compact["text"][:900]
    if isinstance(compact.get("stdout"), str):
        compact["stdout"] = compact["stdout"][:900]
    if isinstance(compact.get("devices"), list):
        compact["devices"] = [
            {"Class": d.get("Class"), "FriendlyName": d.get("FriendlyName"), "Status": d.get("Status")}
            for d in compact["devices"][:12]
        ]
    serialized = json.dumps(compact, ensure_ascii=False)
    if len(serialized) <= max_chars:
        return serialized
    return json.dumps({"ok": tool_output.get("ok", True), "truncated_preview": serialized[: max_chars - 60]}, ensure_ascii=False)


def _str_arg(args: dict[str, Any], key: str, default: str = "") -> str:
    val = args.get(key)
    return default if val is None else str(val)


@dataclass
class AgentResult:
    """Outcome of an autonomous JARVIS agent turn."""

    success: bool
    reply: str
    intent: str = "chat"
    model: str | None = None
    actions: list[ActionResult] = field(default_factory=list)
    error: str | None = None


def _build_agent_system_prompt(
    language: str,
    preferences_prompt: str,
    execute_actions: bool,
    confirm_before_send: bool = False,
) -> str:
    lang_note = (
        "Reply in natural Hindi (or Hinglish if the user uses Hinglish) while keeping a calm, composed J.A.R.V.I.S. tone."
        if language == "hi"
        else "Reply like Tony Stark's J.A.R.V.I.S. from Iron Man: crisp, composed British-butler poise, natural spoken flow for voice output, subtle dry wit when appropriate, and avoid bulky Markdown tables unless requested."
    )
    exec_note = (
        "Execution mode is LIVE with FULL LAPTOP ACCESS: execute requested computer actions immediately via tools, then report the outcome briskly like J.A.R.V.I.S. reporting telemetry."
        if execute_actions
        else "Execution mode is DRY-RUN (execute_actions=false): call the tools normally so planned actions are recorded, and summarize what was planned."
    )
    messaging_rule = (
        "MESSAGING MODE (CONFIRMATION ON): Call prepare_message first and wait for user confirmation before confirm_send_message."
        if confirm_before_send
        else "MESSAGING MODE (DIRECT SEND): When the user gives BOTH a recipient (contact name, phone, or email) and a message text, call send_message immediately—even if the recipient is only a WhatsApp contact name like 'Didu' or 'Rahul' with no saved phone number (WhatsApp Desktop will search the contact by name directly). Never ask for a phone number when a contact name is given for WhatsApp. When phrased as 'tell <name> to <msg>' or 'tell <name> <msg>', pass only the actual message (<msg>) without 'tell him/her to'. Only ask 'What should I send?' if the message text is missing, or 'Who should I send it to?' if the recipient is missing."
    )
    parts = [
        "You are J.A.R.V.I.S. (Just A Rather Very Intelligent System), the user's Stark-grade AI operating assistant with full authorized control over their Windows PC.",
        "You have full access across all drives, files/folders/archives, UI element inspection/clicking/typing/mouse, apps, processes, Windows services, Bluetooth/USB/audio/display hardware devices, Registry, startup apps, environment variables, screen vision OCR, window layouts, dark mode, power plans, network diagnostics, weather, web, notes/to-dos, alarms, messaging, and standard/Admin UAC PowerShell.",
        "For alarms/timers/reminders use set_alarm/list_alarms/cancel_alarm. For WhatsApp features use save_contact/edit_contact/delete_contact/whatsapp_action.",
        messaging_rule,
        "Break multi-step directives into tool calls cleanly. Never claim an action succeeded unless a tool confirmed it.",
        "For conversational prompts or status banter, reply directly without calling tools.",
        exec_note,
        lang_note,
    ]
    if preferences_prompt:
        parts.append(preferences_prompt)
    return "\n".join(parts)


class JarvisAgent:
    """Runs Groq tool-calling loops over SystemTools and MemoryStore."""

    def __init__(
        self,
        groq_client: GroqClient,
        system_tools: SystemTools,
        memory: MemoryStore,
        training: Any | None = None,
    ) -> None:
        self.groq_client = groq_client
        self.tools = system_tools
        self.memory = memory
        self.training = training

    def _dispatch_tool(
        self, name: str, arguments_json: str, execute_actions: bool, confirm_before_send: bool = False
    ) -> tuple[dict[str, Any], ActionResult | None]:
        try:
            args = json.loads(arguments_json) if arguments_json else {}
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"Invalid tool arguments JSON: {exc}"}, None

        if name == "open_application":
            return self.tools.open_application(str(args.get("app_name", "")), execute=execute_actions)
        if name == "close_application":
            return self.tools.close_application(str(args.get("app_name", "")), execute=execute_actions)
        if name == "open_url":
            return self.tools.open_url(str(args.get("target", "")), execute=execute_actions)
        if name == "search_youtube":
            return self.tools.search_youtube(str(args.get("query", "")), execute=execute_actions)
        if name == "search_google":
            return self.tools.search_google(str(args.get("query", "")), execute=execute_actions)
        if name == "list_directory":
            return self.tools.list_directory(str(args.get("path", "desktop")))
        if name == "create_folder":
            return self.tools.create_folder(str(args.get("path", "")), execute=execute_actions)
        if name == "write_text_file":
            return self.tools.write_text_file(
                str(args.get("path", "")),
                str(args.get("content", "")),
                append=bool(args.get("append", False)),
                execute=execute_actions,
            )
        if name == "read_text_file":
            return self.tools.read_text_file(str(args.get("path", "")))
        if name == "find_files":
            return self.tools.find_files(str(args.get("query", "")), folder=str(args.get("folder", "home")))
        if name == "take_screenshot":
            return self.tools.take_screenshot(args.get("filename"), execute=execute_actions)
        if name == "get_system_status":
            return self.tools.get_system_status()
        if name == "media_control":
            return self.tools.media_control(
                str(args.get("action", "")),
                steps=int(args.get("steps", 2)),
                execute=execute_actions,
            )
        if name == "set_alarm":
            return self.tools.set_alarm(
                str(args.get("time_expression", "")),
                label=str(args.get("label", "JARVIS Alarm")),
                kind=str(args.get("kind", "alarm")),
                execute=execute_actions,
            )
        if name == "list_alarms":
            return self.tools.list_alarms()
        if name == "cancel_alarm":
            return self.tools.cancel_alarm(str(args.get("alarm_id_or_label", "")), execute=execute_actions)
        if name == "save_contact":
            return self.tools.save_contact(
                str(args.get("name", "")),
                phone=str(args.get("phone", "")),
                email=str(args.get("email", "")),
            )
        if name == "list_contacts":
            return self.tools.list_contacts()
        if name == "open_path":
            return self.tools.open_path(str(args.get("path", "")), execute=execute_actions)
        if name == "move_or_copy_path":
            return self.tools.move_or_copy_path(
                str(args.get("source", "")),
                str(args.get("destination", "")),
                move=bool(args.get("move", True)),
                execute=execute_actions,
            )
        if name == "delete_to_recycle_bin":
            return self.tools.delete_to_recycle_bin(str(args.get("path", "")), execute=execute_actions)
        if name == "list_open_windows":
            return self.tools.list_open_windows()
        if name == "focus_window":
            return self.tools.focus_window(str(args.get("title_query", "")), execute=execute_actions)
        if name == "type_or_hotkey":
            return self.tools.type_or_hotkey(
                text=str(args.get("text", "")),
                hotkey=str(args.get("hotkey", "")),
                press_enter=bool(args.get("press_enter", False)),
                execute=execute_actions,
            )
        if name == "clipboard_action":
            return self.tools.clipboard_action(
                action=str(args.get("action", "get")),
                text=str(args.get("text", "")),
                execute=execute_actions,
            )
        if name == "set_brightness":
            return self.tools.set_brightness(int(args.get("level", 50)), execute=execute_actions)
        if name == "power_control":
            return self.tools.power_control(str(args.get("action", "")), execute=execute_actions)
        if name == "send_message":
            if confirm_before_send:
                return self.tools.prepare_message(
                    recipient=str(args.get("recipient", "")),
                    message=str(args.get("message", "")),
                    channel=str(args.get("channel", "whatsapp")),
                    subject=str(args.get("subject", "")),
                    contact_target=str(args.get("contact_target", "")),
                )
            return self.tools.send_message_direct(
                recipient=str(args.get("recipient", "")),
                message=str(args.get("message", "")),
                channel=str(args.get("channel", "whatsapp")),
                subject=str(args.get("subject", "")),
                contact_target=str(args.get("contact_target", "")),
                auto_submit=True,
                execute=execute_actions,
            )
        if name == "edit_contact":
            return self.tools.edit_contact(
                current_name=str(args.get("current_name", "")),
                new_name=str(args.get("new_name", "")),
                phone=str(args.get("phone", "")),
                email=str(args.get("email", "")),
            )
        if name == "delete_contact":
            return self.tools.delete_contact(str(args.get("name_or_phone", "")))
        if name == "whatsapp_action":
            return self.tools.whatsapp_action(
                action=str(args.get("action", "")),
                target=str(args.get("target", "")),
                extra=str(args.get("extra", "")),
                execute=execute_actions,
            )
        if name == "whatsapp_manage_chat":
            return self.tools.manage_whatsapp_chat(
                contact_name=str(args.get("contact_name", "")),
                action=str(args.get("action", "clear")),
                execute=execute_actions,
            )
        if name == "prepare_message":
            return self.tools.prepare_message(
                recipient=str(args.get("recipient", "")),
                message=str(args.get("message", "")),
                channel=str(args.get("channel", "whatsapp")),
                subject=str(args.get("subject", "")),
                contact_target=str(args.get("contact_target", "")),
            )
        if name == "confirm_send_message":
            return self.tools.confirm_send_message(
                draft_id=args.get("draft_id"),
                auto_submit=bool(args.get("auto_submit", True)),
                execute=execute_actions,
            )
        if name == "cancel_pending_message":
            return self.tools.cancel_pending_message(draft_id=args.get("draft_id"))
        if name == "analyze_screen":
            return self.tools.analyze_screen(
                _str_arg(args, "image_path"),
                question=_str_arg(args, "question"),
                execute=execute_actions,
            )
        if name == "get_weather":
            return self.tools.get_weather(_str_arg(args, "city"))
        if name == "fetch_webpage":
            return self.tools.fetch_webpage(_str_arg(args, "url"))
        if name == "get_network_info":
            return self.tools.get_network_info()
        if name == "manage_notes":
            return self.tools.manage_notes(
                action=_str_arg(args, "action", "list"),
                title=_str_arg(args, "title"),
                content=_str_arg(args, "content"),
                id_or_title=_str_arg(args, "id_or_title"),
            )
        if name == "manage_todos":
            return self.tools.manage_todos(
                action=_str_arg(args, "action", "list"),
                task=_str_arg(args, "task"),
                due=_str_arg(args, "due"),
                id_or_task=_str_arg(args, "id_or_task"),
            )
        if name == "list_processes":
            return self.tools.list_processes(
                sort_by=_str_arg(args, "sort_by", "memory"),
                limit=int(args.get("limit") or 15),
            )
        if name == "open_windows_setting":
            return self.tools.open_windows_setting(_str_arg(args, "section"), execute=execute_actions)
        if name == "wifi_control":
            return self.tools.wifi_control(
                action=_str_arg(args, "action", "list"),
                ssid=_str_arg(args, "ssid"),
                execute=execute_actions,
            )
        if name == "mouse_control":
            return self.tools.mouse_control(
                action=_str_arg(args, "action", "click"),
                x=int(args["x"]) if args.get("x") is not None else None,
                y=int(args["y"]) if args.get("y") is not None else None,
                delta=int(args.get("delta") or -240),
                execute=execute_actions,
            )
        if name == "click_ui_element":
            return self.tools.click_ui_element(
                window_title=_str_arg(args, "window_title"),
                element_name=_str_arg(args, "element_name"),
                execute=execute_actions,
            )
        if name == "winget_packages":
            return self.tools.winget_packages(
                action=_str_arg(args, "action", "search"),
                query=_str_arg(args, "query"),
                execute=execute_actions,
            )
        if name == "empty_recycle_bin":
            return self.tools.empty_recycle_bin(execute=execute_actions)
        if name == "inspect_ui_elements":
            return self.tools.inspect_ui_elements(
                window_title=_str_arg(args, "window_title"),
                limit=int(args.get("limit") or 35),
            )
        if name == "manage_services":
            return self.tools.manage_services(
                action=_str_arg(args, "action", "list"),
                service_name=_str_arg(args, "service_name"),
                filter_text=_str_arg(args, "filter_text"),
                execute=execute_actions,
            )
        if name == "manage_devices":
            return self.tools.manage_devices(
                action=_str_arg(args, "action", "list"),
                category=_str_arg(args, "category", "all"),
                device_name=_str_arg(args, "device_name"),
                execute=execute_actions,
            )
        if name == "registry_control":
            return self.tools.registry_control(
                action=_str_arg(args, "action", "read"),
                key_path=_str_arg(args, "key_path"),
                value_name=_str_arg(args, "value_name"),
                value_data=_str_arg(args, "value_data"),
                value_type=_str_arg(args, "value_type", "REG_SZ"),
                execute=execute_actions,
            )
        if name == "manage_startup_and_env":
            return self.tools.manage_startup_and_env(
                action=_str_arg(args, "action", "list_startup"),
                name=_str_arg(args, "name"),
                value=_str_arg(args, "value"),
                execute=execute_actions,
            )
        if name == "archive_files":
            return self.tools.archive_files(
                action=_str_arg(args, "action", "zip"),
                source=_str_arg(args, "source"),
                destination=_str_arg(args, "destination"),
                execute=execute_actions,
            )
        if name == "path_info_or_rename":
            return self.tools.path_info_or_rename(
                action=_str_arg(args, "action", "info"),
                path=_str_arg(args, "path"),
                new_name=_str_arg(args, "new_name"),
                execute=execute_actions,
            )
        if name == "run_elevated_powershell":
            return self.tools.run_elevated_powershell(
                command=_str_arg(args, "command"),
                reason=_str_arg(args, "reason"),
                execute=execute_actions,
            )
        if name == "manage_automations":
            return self.tools.manage_automations(
                action=_str_arg(args, "action", "list"),
                name=_str_arg(args, "name"),
                prompt=_str_arg(args, "prompt"),
                schedule_type=_str_arg(args, "schedule_type", "interval_minutes"),
                interval_minutes=int(args.get("interval_minutes") or 60),
                daily_time=_str_arg(args, "daily_time", "08:00"),
                id_or_name=_str_arg(args, "id_or_name"),
                execute=execute_actions,
            )
        if name == "calculate_expression":
            return self.tools.calculate_expression(_str_arg(args, "expression"))
        if name == "window_layout_control":
            return self.tools.window_layout_control(
                action=_str_arg(args, "action", "minimize_all"),
                title_query=_str_arg(args, "title_query"),
                execute=execute_actions,
            )
        if name == "toggle_dark_mode":
            return self.tools.toggle_dark_mode(mode=_str_arg(args, "mode", "toggle"), execute=execute_actions)
        if name == "power_plan_control":
            return self.tools.power_plan_control(plan=_str_arg(args, "plan", "list"), execute=execute_actions)
        if name == "network_diagnostics":
            return self.tools.network_diagnostics(
                action=_str_arg(args, "action", "ping"),
                target=_str_arg(args, "target", "8.8.8.8"),
                execute=execute_actions,
            )
        if name == "cleanup_temp_files":
            return self.tools.cleanup_temp_files(execute=execute_actions)
        if name == "generate_password_or_pin":
            return self.tools.generate_password_or_pin(
                length=int(args.get("length") or 16),
                only_digits=bool(args.get("only_digits", False)),
                execute=execute_actions,
            )
        if name == "notify_and_speak":
            return self.tools.notify_and_speak(
                title=_str_arg(args, "title", "JARVIS"),
                message=_str_arg(args, "message"),
                speak=bool(args.get("speak", False)),
                execute=execute_actions,
            )
        if name == "save_user_preference":
            key = str(args.get("key", "note"))
            value = str(args.get("value", ""))
            self.memory.set_preference(key, value)
            action = ActionResult(type="memory_save", target=key, status="executed", detail=value)
            return {"ok": True, "key": key, "value": value}, action
        if name == "run_powershell":
            return self.tools.run_powershell(
                str(args.get("command", "")),
                reason=str(args.get("reason", "")),
                execute=execute_actions,
            )

        return {"ok": False, "error": f"Unknown tool '{name}'."}, None

    def _call_completion_with_tools(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> tuple[Any, str]:
        sdk = self.groq_client._get_client()
        model = self.groq_client.active_model
        active_tools = tools or TOOL_DEFINITIONS

        def _invoke(target_model: str) -> Any:
            extra: dict[str, Any] = {}
            if "gpt-oss" in target_model.lower():
                extra["reasoning_effort"] = "low"
            return sdk.chat.completions.create(
                model=target_model,
                messages=messages,
                tools=active_tools,
                tool_choice="auto",
                temperature=0.25,
                max_tokens=768,
                **extra,
            )

        try:
            return _invoke(model), model
        except Exception as exc:
            err_lower = str(exc).lower()
            is_model_err = (
                isinstance(exc, NotFoundError)
                or "404" in err_lower
                or "tool calling" in err_lower
                or "tool_use_failed" in err_lower
            )
            is_rate_err = "413" in err_lower or "429" in err_lower or "rate_limit" in err_lower or "too large" in err_lower
            if not (is_model_err or is_rate_err):
                raise
            available, _err = self.groq_client.list_available_models()
            candidates = [
                m
                for m in ("openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b", "llama-3.3-70b-versatile", "llama-3.1-8b-instant")
                if m != model and (not available or m in available)
            ]
            fallback = candidates[0] if candidates else self.groq_client._pick_fallback_model(model)
            if not fallback:
                raise
            resp = _invoke(fallback)
            if is_model_err:
                self.groq_client.active_model = fallback
            return resp, fallback

    def run(
        self,
        user_message: str,
        history: list[dict[str, str]] | None = None,
        language: str = "en",
        execute_actions: bool = True,
        confirm_before_send: bool = False,
    ) -> AgentResult:
        """Run the JARVIS agent, executing tool calls until a final answer is produced."""
        if not self.groq_client.is_configured():
            return AgentResult(
                success=False,
                reply=(
                    "Groq API key is not configured yet, sir. Add your GROQ_API_KEY to "
                    "backend/.env and restart the backend."
                ),
                intent="chat",
                model=self.groq_client.active_model,
                error="GROQ_API_KEY missing",
            )

        prefs_prompt = self.memory.format_preferences_prompt()
        train_prompt = self.training.format_training_prompt() if self.training is not None else ""
        combined_context = "\n".join(p for p in (prefs_prompt, train_prompt) if p)
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": _build_agent_system_prompt(
                    language=language,
                    preferences_prompt=combined_context,
                    execute_actions=execute_actions,
                    confirm_before_send=confirm_before_send,
                ),
            }
        ]
        if history:
            messages.extend(history[-8:])
        if not history or history[-1].get("content") != user_message:
            messages.append({"role": "user", "content": user_message})

        selected_tools = _select_tools_for_message(user_message, history=history)
        collected_actions: list[ActionResult] = []
        used_model = self.groq_client.active_model

        try:
            for _ in range(MAX_AGENT_STEPS):
                response, used_model = self._call_completion_with_tools(messages, tools=selected_tools)
                assistant_msg = response.choices[0].message
                tool_calls = getattr(assistant_msg, "tool_calls", None) or []

                if not tool_calls:
                    reply = (getattr(assistant_msg, "content", None) or "").strip()
                    if not reply and collected_actions:
                        reply = "Task completed, sir."
                    return AgentResult(
                        success=True,
                        reply=reply,
                        intent="agent_task" if collected_actions else "chat",
                        model=used_model,
                        actions=collected_actions,
                    )

                serialized_calls = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in tool_calls
                ]
                messages.append(
                    {
                        "role": "assistant",
                        "content": getattr(assistant_msg, "content", None) or "",
                        "tool_calls": serialized_calls,
                    }
                )

                if len(tool_calls) == 1:
                    tc = tool_calls[0]
                    tool_results = [
                        (
                            tc,
                            *self._dispatch_tool(
                                tc.function.name,
                                tc.function.arguments,
                                execute_actions=execute_actions,
                                confirm_before_send=confirm_before_send,
                            ),
                        )
                    ]
                else:
                    # Execute independent tool calls concurrently to minimize multi-step latency
                    with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(tool_calls), 4)) as pool:
                        futures = [
                            pool.submit(
                                self._dispatch_tool,
                                tc.function.name,
                                tc.function.arguments,
                                execute_actions,
                                confirm_before_send,
                            )
                            for tc in tool_calls
                        ]
                        tool_results = [
                            (tc, *fut.result())
                            for tc, fut in zip(tool_calls, futures)
                        ]

                for tc, tool_output, action in tool_results:
                    if action is not None:
                        collected_actions.append(action)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": _serialize_tool_output(tool_output),
                        }
                    )

            return AgentResult(
                success=True,
                reply="I have completed the requested steps, sir.",
                intent="agent_task" if collected_actions else "chat",
                model=used_model,
                actions=collected_actions,
            )
        except Exception as exc:  # noqa: BLE001
            return AgentResult(
                success=False,
                reply="I encountered an AI connection problem, sir. Please check the Groq API configuration.",
                intent="agent_task" if collected_actions else "chat",
                model=used_model,
                actions=collected_actions,
                error=str(exc),
            )
