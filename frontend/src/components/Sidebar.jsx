import Orb from './Orb';

const MACRO_BUTTONS = [
  { label: 'BRIEFING', cmd: 'Morning briefing' },
  { label: 'CLEAN SLATE', cmd: 'Clean slate protocol' },
  { label: 'SUIT UP', cmd: 'Suit up' },
  { label: 'SCREEN OCR', cmd: 'What is on my screen right now?' },
  { label: 'OPEN WHATSAPP', cmd: 'Open WhatsApp' },
  { label: 'WEATHER', cmd: 'What is the weather right now?' },
];

export default function Sidebar({
  status,
  isThinking,
  isListening,
  isSpeaking,
  telemetry,
  sessions,
  currentSessionId,
  onSelectSession,
  onQuickCommand,
}) {
  const ramPct = telemetry?.ram_total_gb
    ? Math.max(0, Math.min(100, Math.round(((telemetry.ram_total_gb - telemetry.ram_free_gb) / telemetry.ram_total_gb) * 100)))
    : null;

  return (
    <aside className="hud-wing">
      <div className="hud-panel hud-panel--reactor">
        <div className="hud-panel-tag">STARK // ARC REACTOR CORE</div>
        <Orb status={status} isThinking={isThinking} isListening={isListening} isSpeaking={isSpeaking} />
        {telemetry?.ok && (
          <div className="reactor-telemetry">
            <div className="telemetry-mini">
              <span>CPU</span>
              <strong>{telemetry.cpu_percent ?? '--'}%</strong>
            </div>
            <div className="telemetry-mini">
              <span>RAM</span>
              <strong>{ramPct !== null ? `${ramPct}%` : '--'}</strong>
            </div>
            <div className="telemetry-mini">
              <span>BAT</span>
              <strong>{telemetry.battery_percent ?? '--'}%</strong>
            </div>
            <div className="telemetry-mini">
              <span>NET</span>
              <strong>{telemetry.wifi_ssid || 'LOCAL'}</strong>
            </div>
          </div>
        )}
      </div>

      <div className="hud-panel">
        <div className="hud-panel-tag">STARK PROTOCOLS &amp; MACROS</div>
        <div className="macro-grid">
          {MACRO_BUTTONS.map((m) => (
            <button
              key={m.label}
              type="button"
              className="macro-btn"
              disabled={isThinking}
              onClick={() => onQuickCommand(m.cmd)}
            >
              {m.label}
            </button>
          ))}
        </div>
      </div>

      <div className="hud-panel hud-panel--sessions">
        <div className="hud-panel-tag">SESSION LOGS ({sessions.length})</div>
        {sessions.length === 0 ? (
          <div className="hud-muted">No recorded telemetry logs</div>
        ) : (
          <ul className="hud-session-list">
            {sessions.slice(0, 5).map((sess) => (
              <li key={sess.session_id}>
                <button
                  type="button"
                  className={`hud-session-btn ${sess.session_id === currentSessionId ? 'hud-session-btn--active' : ''}`}
                  onClick={() => onSelectSession(sess.session_id)}
                  title={sess.title}
                >
                  <span className="hud-session-name">{sess.title}</span>
                  <span className="hud-session-count">{sess.message_count}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </aside>
  );
}
