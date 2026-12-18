import { useRef, useState } from 'react';

export default function InputBar({
  value,
  onChange,
  onSend,
  disabled,
  language,
  isListening,
  onToggleVoice,
}) {
  const [voiceWarning, setVoiceWarning] = useState('');
  const inputRef = useRef(null);

  const handleSubmit = (event) => {
    event.preventDefault();
    if (!value.trim() || disabled) return;
    onSend(value);
  };

  const handleVoiceClick = (event) => {
    event.stopPropagation();
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setVoiceWarning('Voice recognition is not supported in this browser.');
      return;
    }
    setVoiceWarning('');
    onToggleVoice(SpeechRecognition);
  };

  return (
    <div className="hud-input-wrap">
      {voiceWarning && <div className="voice-warning">{voiceWarning}</div>}
      <form
        className="hud-command-bar"
        onSubmit={handleSubmit}
        onClick={() => inputRef.current?.focus()}
      >
        <button
          type="button"
          className={`hud-mic-btn ${isListening ? 'hud-mic-btn--active' : ''}`}
          onClick={handleVoiceClick}
          disabled={disabled}
          title={isListening ? 'Stop listening' : 'Voice directive'}
          aria-label="Voice input"
        >
          {isListening ? 'REC' : 'MIC'}
        </button>

        <span className="hud-prompt-prefix">&gt;_</span>

        <input
          ref={inputRef}
          type="text"
          className="hud-command-input"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={
            language === 'hi'
              ? 'Type here or speak (English / Hinglish)...'
              : 'Type directive for J.A.R.V.I.S...'
          }
          disabled={disabled}
          autoFocus
        />

        <button
          type="submit"
          className="hud-exec-btn"
          disabled={disabled || !value.trim()}
        >
          EXECUTE ▸
        </button>
      </form>
    </div>
  );
}
