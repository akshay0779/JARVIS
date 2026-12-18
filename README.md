# J.A.R.V.I.S. // MK-VII — Personal AI Operating Assistant

Full-PC React (3D Tactical HUD) + FastAPI + Groq AI assistant for Windows, featuring Stark-inspired holographic telemetry, bilingual English/Hindi support, voice control, adaptive training, and desktop/browser automation.

## Key Features

- **3D Tactical Stark HUD (`frontend/`)**: Real-time 3D holographic Arc Reactor Core, live CPU/RAM/Battery/Wi-Fi gauges, Web Audio Stark SFX, British-accented browser speech synthesis, runtime Groq model switcher, and multi-tab workspace (`01 CONSOLE`, `02 AUTOMATIONS`, `03 TASKS`, `04 ARCHIVE`, `05 MACROS`, `06 SYSTEM`, `08 TRAINING`, `07 SPECS`).
- **Full Windows PC Control (`backend/app/automation/`)**: Launch/close any installed desktop or Store app, browse/search across all drives, manage files/archives/hashes, inspect & click UI Automation elements, control mouse/keyboard/clipboard, toggle Dark/Light Mode, adjust brightness/volume/power plans, manage Windows services/Registry/Bluetooth/Wi-Fi/startup apps, flush DNS, clean `%TEMP%`, generate passwords, and trigger Admin UAC PowerShell.
- **Messaging & Automations**: WhatsApp Desktop automation (by contact name or phone number, Contacts CRUD, calls, chat management) and recurring/daily scheduled autonomous tasks.
- **Always-On Background Voice & Screen Vision**: Native Windows `System.Speech` background `"Hey JARVIS"` listener (works even when the browser is closed) plus Windows WinRT OCR + visual bitmap screen analysis.
- **Adaptive Training Center (`08 TRAINING`)**: Inline & UI custom command shortcuts (`"When I say coding mode, open Visual Studio Code"`), `👍`/`👎` feedback learning, PC profile indexing, and OpenAI/Groq-compatible `.jsonl` dataset export.
- **Continuous Background Server**: Watchdog scripts (`start_jarvis_background.vbs`, `jarvis_service.ps1`, `stop_jarvis.ps1`) keep backend (`:8000`) and frontend (`:5173`) running persistently.

## Setup & Run

### 1. Backend

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Add your Groq API key inside `backend\.env`, then run:

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Run tests:

```powershell
.\venv\Scripts\python.exe -m pytest -v
```

### 2. Frontend

```powershell
cd frontend
npm install
npm run build
npm run preview -- --host 127.0.0.1 --port 5173
```

Open `http://127.0.0.1:5173/` (or launch the continuous background service via `start_jarvis_background.vbs`).
