import { useEffect, useState } from 'react';

const NAV_TABS = [
  { id: 'home', code: '01', label: 'CONSOLE' },
  { id: 'automations', code: '02', label: 'AUTOMATIONS' },
  { id: 'notes', code: '03', label: 'TASKS' },
  { id: 'history', code: '04', label: 'ARCHIVE' },
  { id: 'favorites', code: '05', label: 'MACROS' },
  { id: 'settings', code: '06', label: 'SYSTEM' },
  { id: 'training', code: '08', label: 'TRAINING' },
  { id: 'about', code: '07', label: 'SPECS' },
];

export default function Header({
  activeTab,
  onSelectTab,
  sessionTitle,
  backendHealth,
  availableModels = [],
  onSelectModel,
  onClearMemory,
  onNewChat,
  language,
  onChangeLanguage,
  wakeWordActive,
  onToggleWakeWord,
  speakReplies,
  onToggleSpeak,
  sfxEnabled,
  onToggleSfx,
}) {
  const [clock, setClock] = useState(() => new Date().toLocaleTimeString([], { hour12: false }));

  useEffect(() => {
    const t = setInterval(() => {
      setClock(new Date().toLocaleTimeString([], { hour12: false }));
    }, 1000);
    return () => clearInterval(t);
  }, []);

  const isOnline = backendHealth?.status === 'ok';
  const groqReady = Boolean(backendHealth?.groq_configured);
  const modelName = backendHealth?.active_model || 'unconfigured';
  const fallbackPresets = ['openai/gpt-oss-20b', 'qwen/qwen3.8-27b', 'openai/gpt-oss-120b'];
  const baseChoices = availableModels.length > 0 ? availableModels : fallbackPresets;
  const modelChoices = Array.from(new Set([modelName, ...baseChoices].filter((m) => m && m !== 'unconfigured')));

  return (
    <header className="hud-topbar">
      <div className="hud-topbar-row">
        <div className="hud-brand">
          <div className="hud-emblem">J7</div>
          <div>
            <div className="hud-title">J.A.R.V.I.S // MK-VII</div>
            <div className="hud-subtitle">{sessionTitle || 'Tactical AI Interface'} · {clock}</div>
          </div>
        </div>

        <div className="hud-telemetry-group">
          <div className="hud-lang-switch">
            <button
              type="button"
              className={`hud-chip-btn ${language === 'en' ? 'hud-chip-btn--gold' : ''}`}
              onClick={() => onChangeLanguage('en')}
            >
              EN
            </button>
            <button
              type="button"
              className={`hud-chip-btn ${language === 'hi' ? 'hud-chip-btn--gold' : ''}`}
              onClick={() => onChangeLanguage('hi')}
            >
              HI
            </button>
          </div>

          <button
            type="button"
            className={`hud-chip-btn ${wakeWordActive ? 'hud-chip-btn--live' : ''}`}
            onClick={onToggleWakeWord}
            title="Toggle continuous 'Hey JARVIS' wake-word listening"
          >
            {wakeWordActive ? '● AUTO-PILOT: ON' : 'AUTO-PILOT: OFF'}
          </button>

          {onToggleSpeak && (
            <button
              type="button"
              className={`hud-chip-btn ${speakReplies ? 'hud-chip-btn--gold' : ''}`}
              onClick={onToggleSpeak}
              title="Toggle J.A.R.V.I.S. spoken voice replies"
            >
              {speakReplies ? 'VOICE: ON' : 'VOICE: OFF'}
            </button>
          )}

          {onToggleSfx && (
            <button
              type="button"
              className={`hud-chip-btn ${sfxEnabled ? 'hud-chip-btn--gold' : ''}`}
              onClick={onToggleSfx}
              title="Toggle Stark HUD sound effects"
            >
              {sfxEnabled ? 'SFX: ON' : 'SFX: OFF'}
            </button>
          )}

          <div className={`hud-status-pill ${isOnline ? 'hud-status-pill--ok' : 'hud-status-pill--down'}`}>
            <span className={`status-dot ${isOnline ? 'status-dot--online' : 'status-dot--offline'}`} />
            <span>{isOnline ? 'CORE ONLINE' : 'CORE OFFLINE'}</span>
          </div>

          <div
            className={`hud-status-pill ${groqReady ? 'hud-status-pill--ok' : 'hud-status-pill--warn'}`}
            title={`Active AI model: ${modelName}`}
          >
            {groqReady && onSelectModel ? (
              <select
                className="hud-model-select"
                aria-label="Select Groq AI Model"
                value={modelName}
                onChange={(e) => onSelectModel(e.target.value)}
              >
                {modelChoices.map((m) => (
                  <option key={m} value={m}>
                    {m === 'qwen/qwen3.8-27b'
                      ? '⚡ Qwen 27B (Fastest)'
                      : m === 'openai/gpt-oss-20b'
                        ? '◆ GPT-OSS 20B'
                        : m === 'openai/gpt-oss-120b'
                          ? '🧠 GPT-OSS 120B'
                          : m === 'allam-2-7b'
                            ? '💬 Allam 7B (Chat Only)'
                            : m}
                  </option>
                ))}
              </select>
            ) : (
              <span>{groqReady ? modelName : 'GROQ KEY MISSING'}</span>
            )}
          </div>

          <button type="button" className="hud-chip-btn hud-chip-btn--gold" onClick={onNewChat}>
            + NEW
          </button>

          {activeTab === 'home' && (
            <button type="button" className="hud-chip-btn" onClick={onClearMemory} title="Clear active session memory">
              PURGE
            </button>
          )}
        </div>
      </div>

      <nav className="hud-mode-dock" aria-label="HUD sections">
        {NAV_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            className={`hud-tab ${activeTab === tab.id ? 'hud-tab--active' : ''}`}
            onClick={() => onSelectTab(tab.id)}
          >
            <span className="hud-tab-code">{tab.code}</span>
            <span>{tab.label}</span>
          </button>
        ))}
      </nav>
    </header>
  );
}
