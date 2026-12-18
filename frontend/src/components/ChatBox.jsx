import { useEffect, useRef } from 'react';

export default function ChatBox({
  messages,
  isThinking,
  onPinFavorite,
  onRateReply,
  ratedMessages = {},
  handledDrafts = {},
  onConfirmDraft,
  onCancelDraft,
}) {
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isThinking]);

  if (messages.length === 0 && !isThinking) {
    return (
      <div className="comms-empty">
        <div className="comms-reticle">+</div>
        <p className="comms-empty-title">TACTICAL UPLINK ESTABLISHED</p>
        <p className="comms-empty-sub">
          Issue any voice or text directive: control apps, message WhatsApp contacts by name,
          analyze your screen, schedule routines, or query files.
        </p>
      </div>
    );
  }

  return (
    <div className="comms-feed" role="log" aria-live="polite">
      {messages.map((msg, idx) => {
        const isUser = msg.role === 'user';
        return (
          <div key={msg.id || idx} className={`comms-row ${isUser ? 'comms-row--user' : 'comms-row--ai'}`}>
            <div className={`comms-card ${isUser ? 'comms-card--user' : 'comms-card--ai'}`}>
              <div className="comms-header">
                <span className="comms-sender">{isUser ? 'OPERATOR // TX' : 'J.A.R.V.I.S // RX'}</span>
                {msg.intent && msg.intent !== 'chat' && (
                  <span className="comms-badge">{msg.intent}</span>
                )}
                {!isUser && typeof msg.latencyMs === 'number' && (
                  <span className="comms-latency" title={msg.model || 'Response time'}>
                    {msg.latencyMs}ms
                  </span>
                )}
                {!isUser && onRateReply && msg.intent !== 'error' && (
                  <div className="comms-feedback-group">
                    <button
                      type="button"
                      className={`rate-btn ${ratedMessages[msg.id] === 'good' ? 'rate-btn--active' : ''}`}
                      onClick={() => onRateReply(msg, idx, 'good')}
                      title="Good response (save to JARVIS training)"
                    >
                      👍
                    </button>
                    <button
                      type="button"
                      className={`rate-btn ${ratedMessages[msg.id] === 'corrected' ? 'rate-btn--bad' : ''}`}
                      onClick={() => onRateReply(msg, idx, 'bad')}
                      title="Teach JARVIS a better reply or shortcut"
                    >
                      👎
                    </button>
                  </div>
                )}
                {isUser && onPinFavorite && (
                  <button
                    type="button"
                    className="pin-btn"
                    onClick={() => onPinFavorite(msg.content)}
                    title="Save directive to Macros"
                  >
                    ★
                  </button>
                )}
              </div>

              <div className="comms-body">{msg.content}</div>

              {Array.isArray(msg.actions) && msg.actions.length > 0 && (
                <div className="action-chips">
                  {msg.actions.map((act, actionIdx) => {
                    const isDraft = act.type === 'message_draft' && act.draft_id;
                    const draftState = isDraft ? handledDrafts[act.draft_id] : null;
                    return (
                      <div key={actionIdx} className="action-chip">
                        <span className={`action-chip-status action-chip-status--${act.status}`}>
                          {act.status}
                        </span>
                        <span>{act.detail}</span>
                        {isDraft && !draftState && (
                          <div className="draft-controls">
                            <button
                              type="button"
                              className="draft-btn draft-btn--confirm"
                              onClick={() => onConfirmDraft?.(act.draft_id)}
                            >
                              Confirm &amp; Send
                            </button>
                            <button
                              type="button"
                              className="draft-btn draft-btn--cancel"
                              onClick={() => onCancelDraft?.(act.draft_id)}
                            >
                              Cancel
                            </button>
                          </div>
                        )}
                        {isDraft && draftState && (
                          <span className="draft-resolved-tag">{draftState}</span>
                        )}
                        {act.url && (
                          <a href={act.url} target="_blank" rel="noreferrer" className="action-chip-link">
                            LAUNCH ↗
                          </a>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        );
      })}

      {isThinking && (
        <div className="comms-row comms-row--ai">
          <div className="comms-card comms-card--ai comms-card--thinking">
            <span className="thinking-dots">
              <span />
              <span />
              <span />
            </span>
            <span>PROCESSING DIRECTIVE...</span>
          </div>
        </div>
      )}

      <div ref={bottomRef} />
    </div>
  );
}
