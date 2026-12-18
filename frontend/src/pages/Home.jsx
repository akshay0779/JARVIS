import { useCallback, useEffect, useRef, useState } from 'react';
import ChatBox from '../components/ChatBox';
import Header from '../components/Header';
import InputBar from '../components/InputBar';
import Sidebar from '../components/Sidebar';
import { playHudChime } from '../utils/starkFx';
import {
  addTrainingRule,
  cancelMessage,
  clearMemory,
  confirmMessage,
  createAutomation,
  createNote,
  createTodo,
  deleteAutomation,
  deleteContact,
  deleteNote,
  deleteTodo,
  deleteTrainingExample,
  deleteTrainingRule,
  editContact,
  exportTrainingDataset,
  getAutomations,
  getCapabilities,
  getContacts,
  getHealth,
  getHistory,
  getHistorySession,
  getLaptopTelemetry,
  getModels,
  getPermissions,
  getProductivity,
  getTrainingSummary,
  getVoiceStatus,
  recordTrainingFeedback,
  runAutomationNow,
  runLaptopAction,
  saveContact,
  scanLaptopTraining,
  selectModel,
  sendChatMessage,
  speakAloud,
  toggleAutomation,
  toggleBackgroundVoice,
  toggleTodo,
  updatePermissions,
} from '../services/api';
import './Home.css';

const DEFAULT_FAVORITES = [
  'Open YouTube and search FastAPI tutorial',
  'Check my PC CPU, RAM, and disk space',
  'Take a screenshot',
  'Create a folder called JarvisNotes on Desktop',
  'Open WhatsApp',
];

function createSessionId() {
  return `session-${Date.now()}`;
}

export default function Home() {
  const [activeTab, setActiveTab] = useState('home');
  const [language, setLanguage] = useState('en');
  const [sessionId, setSessionId] = useState('default');
  const [sessionTitle, setSessionTitle] = useState('JARVIS Core Interface');
  const [sessions, setSessions] = useState([]);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [isThinking, setIsThinking] = useState(false);
  const [isListening, setIsListening] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [sfxEnabled, setSfxEnabled] = useState(true);
  const [backendHealth, setBackendHealth] = useState(null);
  const [modelsInfo, setModelsInfo] = useState(null);
  const [capabilities, setCapabilities] = useState(null);
  const [contacts, setContacts] = useState([]);
  const [contactForm, setContactForm] = useState({ name: '', phone: '', email: '' });
  const [editingContactName, setEditingContactName] = useState(null);
  const [editContactForm, setEditContactForm] = useState({ newName: '', phone: '', email: '' });
  const [notes, setNotes] = useState([]);
  const [todos, setTodos] = useState([]);
  const [noteForm, setNoteForm] = useState({ title: '', content: '' });
  const [todoInput, setTodoInput] = useState('');
  const [automations, setAutomations] = useState([]);
  const [autoForm, setAutoForm] = useState({
    name: '',
    prompt: '',
    scheduleType: 'interval_minutes',
    intervalMinutes: 30,
    dailyTime: '08:00',
  });
  const [runningAutoId, setRunningAutoId] = useState(null);
  const [wakeWordActive, setWakeWordActive] = useState(false);
  const [laptopTelemetry, setLaptopTelemetry] = useState(null);
  const [brightnessLevel, setBrightnessLevel] = useState(70);
  const [laptopFeedback, setLaptopFeedback] = useState('');
  const [permissions, setPermissions] = useState({
    all_drives_access: true,
    process_service_control: true,
    ui_input_control: true,
    shell_access: true,
    system_hardware_control: true,
    allow_admin_elevation: true,
  });
  const [bgVoiceStatus, setBgVoiceStatus] = useState(null);
  const [trainingSummary, setTrainingSummary] = useState(null);
  const [trainRuleForm, setTrainRuleForm] = useState({ phrase: '', actionPrompt: '', reply: '' });
  const [trainStatus, setTrainStatus] = useState('');
  const [ratedMessages, setRatedMessages] = useState({});
  const [handledDrafts, setHandledDrafts] = useState({});
  const [executeActions, setExecuteActions] = useState(true);
  const [confirmBeforeSend, setConfirmBeforeSend] = useState(false);
  const [speakReplies, setSpeakReplies] = useState(true);
  const [handsFreeVoice, setHandsFreeVoice] = useState(false);
  const [favorites, setFavorites] = useState(() => {
    try {
      const saved = localStorage.getItem('jarvis_favorites');
      return saved ? JSON.parse(saved) : DEFAULT_FAVORITES;
    } catch {
      return DEFAULT_FAVORITES;
    }
  });

  const recognitionRef = useRef(null);
  const wakeRecRef = useRef(null);
  const wakeActiveRef = useRef(false);
  const isSpeakingRef = useRef(false);

  const refreshStatus = useCallback(async () => {
    try {
      const [healthData, historyData] = await Promise.all([getHealth(), getHistory()]);
      setBackendHealth(healthData);
      setSessions(historyData);
    } catch {
      setBackendHealth({ status: 'offline' });
    }
  }, []);

  useEffect(() => {
    refreshStatus();
    getModels().then(setModelsInfo).catch(() => {});
    getLaptopTelemetry(false).then(setLaptopTelemetry).catch(() => {});
    const timer = setInterval(refreshStatus, 15000);
    return () => clearInterval(timer);
  }, [refreshStatus]);

  const refreshProductivity = useCallback(() => {
    getProductivity()
      .then((d) => {
        setNotes(d.notes || []);
        setTodos(d.todos || []);
      })
      .catch(() => {});
  }, []);

  const refreshAutomations = useCallback(() => {
    getAutomations()
      .then((d) => setAutomations(d.automations || []))
      .catch(() => {});
  }, []);

  const refreshLaptopTelemetry = useCallback((force = false) => {
    getLaptopTelemetry(force)
      .then((d) => setLaptopTelemetry(d))
      .catch(() => setLaptopTelemetry({ ok: false, error: 'Unable to fetch telemetry' }));
  }, []);

  const handleRefreshTelemetry = () => {
    setLaptopFeedback('');
    refreshLaptopTelemetry(true);
  };

  const handleTogglePermission = async (key, checked) => {
    const next = { ...permissions, [key]: checked };
    setPermissions(next);
    try {
      const res = await updatePermissions(next);
      if (res?.permissions) setPermissions(res.permissions);
    } catch {
      // ignore transient error
    }
  };

  const handleGrantAllAccess = async () => {
    const allTrue = {
      all_drives_access: true,
      process_service_control: true,
      ui_input_control: true,
      shell_access: true,
      system_hardware_control: true,
      allow_admin_elevation: true,
    };
    setExecuteActions(true);
    setConfirmBeforeSend(false);
    setPermissions(allTrue);
    try {
      const res = await updatePermissions(allTrue);
      if (res?.permissions) setPermissions(res.permissions);
      setLaptopFeedback('All computer permissions granted across drives, apps, UI, shell, registry & admin.');
    } catch {
      // ignore transient error
    }
  };

  const handleToggleBgVoice = async (enabled) => {
    try {
      const res = await toggleBackgroundVoice(enabled);
      setBgVoiceStatus(res);
    } catch {
      // ignore transient error
    }
  };

  const handleSelectModel = async (nextModel) => {
    try {
      const res = await selectModel(nextModel);
      if (res?.active_model) {
        setBackendHealth((prev) => ({ ...(prev || { status: 'ok', groq_configured: true }), active_model: res.active_model }));
        setModelsInfo((prev) => (prev ? { ...prev, active_model: res.active_model } : prev));
      }
    } catch {
      // ignore transient errors
    }
  };

  const handleLaptopAction = async (action, value = null) => {
    setLaptopFeedback(`Executing ${action}...`);
    try {
      const res = await runLaptopAction({ action, value });
      setLaptopFeedback(res?.action?.detail || (res?.success ? 'Done' : 'Failed'));
      if (['close_app', 'empty_recycle_bin'].includes(action)) {
        refreshLaptopTelemetry();
      }
    } catch (err) {
      setLaptopFeedback(`Error: ${err.message}`);
    }
  };

  const refreshTraining = useCallback(() => {
    getTrainingSummary().then(setTrainingSummary).catch(() => {});
  }, []);

  const handleScanTraining = async () => {
    setTrainStatus('Scanning PC apps, drives, contacts, and Desktop...');
    try {
      await scanLaptopTraining();
      refreshTraining();
      setTrainStatus('Laptop knowledge indexed and trained.');
    } catch (err) {
      setTrainStatus(`Scan error: ${err.message}`);
    }
  };

  const handleAddTrainRule = async (e) => {
    e.preventDefault();
    if (!trainRuleForm.phrase.trim() || (!trainRuleForm.actionPrompt.trim() && !trainRuleForm.reply.trim())) return;
    try {
      await addTrainingRule(trainRuleForm);
      setTrainRuleForm({ phrase: '', actionPrompt: '', reply: '' });
      setTrainStatus('Learned custom command shortcut.');
      refreshTraining();
    } catch (err) {
      setTrainStatus(`Save failed: ${err.message}`);
    }
  };

  const handleDeleteTrainRule = async (ruleId) => {
    await deleteTrainingRule(ruleId).catch(() => {});
    refreshTraining();
  };

  const handleDeleteTrainExample = async (exampleId) => {
    await deleteTrainingExample(exampleId).catch(() => {});
    refreshTraining();
  };

  const handleExportTraining = async () => {
    try {
      const res = await exportTrainingDataset();
      const blob = new Blob([res.jsonl || ''], { type: 'application/x-ndjson' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = res.filename || 'jarvis_training_dataset.jsonl';
      a.click();
      URL.revokeObjectURL(url);
      setTrainStatus(`Exported ${res.lines || 0} training example(s) as JSONL.`);
    } catch (err) {
      setTrainStatus(`Export failed: ${err.message}`);
    }
  };

  const handleRateReply = async (msg, msgIdx, rating) => {
    const prevUser = [...messages].slice(0, msgIdx).reverse().find((m) => m.role === 'user');
    const userPrompt = prevUser?.content || '';
    if (!userPrompt) return;
    let correction = '';
    if (rating === 'bad') {
      const promptInput = window.prompt('Teach JARVIS the preferred response or command for this prompt:', '');
      if (promptInput === null) return;
      correction = promptInput.trim();
    }
    try {
      await recordTrainingFeedback({
        userPrompt,
        assistantReply: msg.content,
        rating,
        correction,
      });
      setRatedMessages((p) => ({ ...p, [msg.id]: correction || rating === 'bad' ? 'corrected' : 'good' }));
      refreshTraining();
    } catch {
      // ignore transient errors
    }
  };

  useEffect(() => {
    if (activeTab === 'settings') {
      getModels().then(setModelsInfo).catch(() => setModelsInfo(null));
      getCapabilities().then(setCapabilities).catch(() => setCapabilities(null));
      getContacts().then((d) => setContacts(d.contacts || [])).catch(() => setContacts([]));
      getPermissions().then((d) => d?.permissions && setPermissions(d.permissions)).catch(() => {});
      getVoiceStatus().then(setBgVoiceStatus).catch(() => {});
      refreshLaptopTelemetry();
    }
    if (activeTab === 'notes') {
      refreshProductivity();
    }
    if (activeTab === 'automations') {
      refreshAutomations();
    }
    if (activeTab === 'training') {
      refreshTraining();
    }
  }, [activeTab, refreshProductivity, refreshAutomations, refreshLaptopTelemetry, refreshTraining]);

  useEffect(() => {
    try {
      localStorage.setItem('jarvis_favorites', JSON.stringify(favorites));
    } catch {
      // ignore storage errors
    }
  }, [favorites]);

  const speakText = (text) => {
    if ((!speakReplies && !wakeActiveRef.current) || typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    const cleanSpeech = String(text || '')
      .replace(/```[\s\S]*?```/g, '')
      .replace(/[*_`#|]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 600);
    if (!cleanSpeech) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(cleanSpeech);
    if (language === 'hi') {
      utterance.lang = 'hi-IN';
    } else {
      const voices = window.speechSynthesis.getVoices?.() || [];
      const britishVoice =
        voices.find((v) => /google uk english male|microsoft george|microsoft ryan|daniel/i.test(v.name)) ||
        voices.find((v) => /en-gb/i.test(v.lang)) ||
        voices.find((v) => /en/i.test(v.lang));
      if (britishVoice) utterance.voice = britishVoice;
      utterance.lang = britishVoice?.lang || 'en-GB';
      utterance.pitch = 0.94;
      utterance.rate = 1.03;
    }
    isSpeakingRef.current = true;
    setIsSpeaking(true);
    utterance.onend = () => {
      isSpeakingRef.current = false;
      setIsSpeaking(false);
    };
    utterance.onerror = () => {
      isSpeakingRef.current = false;
      setIsSpeaking(false);
    };
    window.speechSynthesis.speak(utterance);
  };

  const handleSend = async (textToSend) => {
    const trimmed = textToSend.trim();
    if (!trimmed || isThinking) return;

    playHudChime('send', sfxEnabled);
    setActiveTab('home');
    setInput('');
    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: 'user', content: trimmed },
    ]);
    setIsThinking(true);
    const t0 = performance.now();

    try {
      const res = await sendChatMessage({
        message: trimmed,
        sessionId,
        language,
        executeActions,
        confirmBeforeSend,
      });
      const elapsed = typeof res.latency_ms === 'number' ? res.latency_ms : Math.round(performance.now() - t0);

      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: 'assistant',
          content: res.reply,
          intent: res.intent,
          actions: res.actions || [],
          model: res.model,
          latencyMs: elapsed,
        },
      ]);
      playHudChime(res.success ? 'ack' : 'warn', sfxEnabled);
      speakText(res.reply);
      getHistory().then(setSessions).catch(() => {});
    } catch (err) {
      playHudChime('warn', sfxEnabled);
      setMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: 'assistant',
          content: `Backend connection failed: ${err.message}. Make sure FastAPI is running on http://127.0.0.1:8000.`,
          intent: 'error',
        },
      ]);
    } finally {
      setIsThinking(false);
    }
  };

  const handleNewChat = () => {
    const nextId = createSessionId();
    setSessionId(nextId);
    setSessionTitle('New JARVIS Session');
    setMessages([]);
    setActiveTab('home');
  };

  const handleSelectSession = async (targetSessionId) => {
    try {
      const detail = await getHistorySession(targetSessionId);
      setSessionId(detail.session_id);
      setSessionTitle(detail.title);
      setMessages(detail.messages || []);
      setActiveTab('home');
    } catch {
      // ignore missing session
    }
  };

  const handleClearMemory = async () => {
    try {
      await clearMemory(sessionId);
      setMessages([]);
      refreshStatus();
    } catch {
      // ignore
    }
  };

  const handleToggleVoice = (SpeechRecognition) => {
    if (isListening && recognitionRef.current) {
      recognitionRef.current.stop();
      setIsListening(false);
      return;
    }
    const recognition = new SpeechRecognition();
    recognition.lang = language === 'hi' ? 'hi-IN' : 'en-US';
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    recognition.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript || '';
      if (transcript) {
        if (handsFreeVoice) {
          handleSend(transcript);
        } else {
          setInput(transcript);
        }
      }
    };
    recognition.onerror = () => setIsListening(false);
    recognition.onend = () => setIsListening(false);

    recognitionRef.current = recognition;
    setIsListening(true);
    recognition.start();
  };

  const handlePinFavorite = (commandText) => {
    setFavorites((prev) => (prev.includes(commandText) ? prev : [commandText, ...prev]));
  };

  const handleConfirmDraft = async (draftId) => {
    setHandledDrafts((prev) => ({ ...prev, [draftId]: 'Sending...' }));
    try {
      const res = await confirmMessage(draftId);
      setHandledDrafts((prev) => ({ ...prev, [draftId]: res.success ? 'Sent' : 'Failed' }));
      setMessages((prev) => [
        ...prev,
        {
          id: `msg-conf-${Date.now()}`,
          role: 'assistant',
          content: res.message,
          intent: 'send_message',
          actions: res.action ? [res.action] : [],
        },
      ]);
      speakText(res.message);
    } catch (err) {
      setHandledDrafts((prev) => ({ ...prev, [draftId]: 'Failed' }));
      setMessages((prev) => [
        ...prev,
        {
          id: `msg-err-${Date.now()}`,
          role: 'assistant',
          content: `Could not confirm message: ${err.message}`,
          intent: 'error',
        },
      ]);
    }
  };

  const handleCancelDraft = async (draftId) => {
    try {
      const res = await cancelMessage(draftId);
      setHandledDrafts((prev) => ({ ...prev, [draftId]: 'Cancelled' }));
      setMessages((prev) => [
        ...prev,
        {
          id: `msg-canc-${Date.now()}`,
          role: 'assistant',
          content: res.message,
          intent: 'cancel_message',
          actions: res.action ? [res.action] : [],
        },
      ]);
    } catch (err) {
      setHandledDrafts((prev) => ({ ...prev, [draftId]: 'Error' }));
    }
  };

  const handleSaveContactSubmit = async (event) => {
    event.preventDefault();
    if (!contactForm.name.trim()) return;
    try {
      await saveContact(contactForm);
      setContactForm({ name: '', phone: '', email: '' });
      const data = await getContacts();
      setContacts(data.contacts || []);
    } catch {
      // ignore
    }
  };

  const handleStartEditContact = (contact) => {
    setEditingContactName(contact.name);
    setEditContactForm({
      newName: contact.name,
      phone: contact.phone || '',
      email: contact.email || '',
    });
  };

  const handleSaveEditContact = async (event) => {
    event.preventDefault();
    if (!editingContactName) return;
    try {
      await editContact(editingContactName, editContactForm);
      setEditingContactName(null);
      const data = await getContacts();
      setContacts(data.contacts || []);
    } catch {
      // ignore
    }
  };

  const handleDeleteContact = async (name) => {
    try {
      await deleteContact(name);
      const data = await getContacts();
      setContacts(data.contacts || []);
    } catch {
      // ignore
    }
  };

  const handleAddNoteSubmit = async (event) => {
    event.preventDefault();
    if (!noteForm.content.trim()) return;
    await createNote({ title: noteForm.title || 'Note', content: noteForm.content });
    setNoteForm({ title: '', content: '' });
    refreshProductivity();
  };

  const handleDeleteNote = async (id) => {
    await deleteNote(id);
    refreshProductivity();
  };

  const handleAddTodoSubmit = async (event) => {
    event.preventDefault();
    if (!todoInput.trim()) return;
    await createTodo({ task: todoInput });
    setTodoInput('');
    refreshProductivity();
  };

  const handleToggleTodo = async (id) => {
    await toggleTodo(id);
    refreshProductivity();
  };

  const handleDeleteTodo = async (id) => {
    await deleteTodo(id);
    refreshProductivity();
  };

  const handleCreateAutomation = async (event) => {
    event.preventDefault();
    if (!autoForm.prompt.trim()) return;
    await createAutomation(autoForm);
    setAutoForm({
      name: '',
      prompt: '',
      scheduleType: 'interval_minutes',
      intervalMinutes: 30,
      dailyTime: '08:00',
    });
    refreshAutomations();
  };

  const handleToggleAutomation = async (id) => {
    await toggleAutomation(id);
    refreshAutomations();
  };

  const handleRunAutomationNow = async (id) => {
    setRunningAutoId(id);
    try {
      await runAutomationNow(id);
      refreshAutomations();
    } finally {
      setRunningAutoId(null);
    }
  };

  const handleDeleteAutomation = async (id) => {
    await deleteAutomation(id);
    refreshAutomations();
  };

  const stopWakeWord = useCallback(() => {
    wakeActiveRef.current = false;
    setWakeWordActive(false);
    setIsListening(false);
    if (wakeRecRef.current) {
      try {
        wakeRecRef.current.onend = null;
        wakeRecRef.current.stop();
      } catch {
        // ignore
      }
      wakeRecRef.current = null;
    }
  }, []);

  const handleToggleWakeWord = () => {
    if (wakeWordActive) {
      stopWakeWord();
      return;
    }
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setMessages((prev) => [
        ...prev,
        {
          id: `wake-err-${Date.now()}`,
          role: 'assistant',
          content: 'Wake-word Auto-Pilot requires a browser with Web Speech Recognition (Chrome/Edge).',
          intent: 'error',
        },
      ]);
      return;
    }

    wakeActiveRef.current = true;
    setWakeWordActive(true);
    setSpeakReplies(true);
    setIsListening(true);

    const startLoop = () => {
      if (!wakeActiveRef.current) return;
      const rec = new SpeechRecognition();
      rec.continuous = true;
      rec.interimResults = false;
      rec.lang = language === 'hi' ? 'hi-IN' : 'en-US';

      rec.onresult = (event) => {
        if (isSpeakingRef.current) return;
        const last = event.results?.[event.results.length - 1];
        const transcript = (last?.[0]?.transcript || '').trim();
        if (!transcript) return;
        const match = transcript.match(/\b(?:hey\s+|ok\s+)?jarvis[,:\s]*(.*)$/i);
        if (match) {
          const command = (match[1] || '').trim();
          if (command) {
            handleSend(command);
          } else {
            speakText('Yes, sir. Listening.');
          }
        }
      };

      rec.onerror = () => {
        // restart on transient speech recognition errors
      };

      rec.onend = () => {
        if (wakeActiveRef.current) {
          setTimeout(startLoop, 300);
        } else {
          setIsListening(false);
        }
      };

      wakeRecRef.current = rec;
      try {
        rec.start();
      } catch {
        // ignore double-start
      }
    };

    startLoop();
  };

  useEffect(() => () => stopWakeWord(), [stopWakeWord]);

  const renderMainContent = () => {
    if (activeTab === 'automations') {
      return (
        <section className="panel-view">
          <h2>Autonomous Scheduled Routines</h2>
          <p className="panel-muted">
            Create background tasks JARVIS will execute automatically on a schedule while the backend is running.
          </p>

          <div className="settings-card">
            <h3>New Automation Routine</h3>
            <form className="automation-form" onSubmit={handleCreateAutomation}>
              <input
                type="text"
                placeholder="Routine Name (e.g. Morning Briefing)"
                value={autoForm.name}
                onChange={(e) => setAutoForm((p) => ({ ...p, name: e.target.value }))}
              />
              <input
                type="text"
                placeholder="What should JARVIS do? (e.g. Check weather and summarize my tasks)"
                value={autoForm.prompt}
                onChange={(e) => setAutoForm((p) => ({ ...p, prompt: e.target.value }))}
              />
              <select
                value={autoForm.scheduleType}
                onChange={(e) => setAutoForm((p) => ({ ...p, scheduleType: e.target.value }))}
              >
                <option value="interval_minutes">Every N minutes</option>
                <option value="daily_time">Daily at time</option>
              </select>
              {autoForm.scheduleType === 'interval_minutes' ? (
                <input
                  type="number"
                  min={1}
                  max={10080}
                  value={autoForm.intervalMinutes}
                  onChange={(e) => setAutoForm((p) => ({ ...p, intervalMinutes: e.target.value }))}
                />
              ) : (
                <input
                  type="time"
                  value={autoForm.dailyTime}
                  onChange={(e) => setAutoForm((p) => ({ ...p, dailyTime: e.target.value }))}
                />
              )}
              <button type="submit" className="header-action-btn">Create Automation</button>
            </form>
          </div>

          <div className="contacts-list">
            {automations.length === 0 ? (
              <p className="panel-muted">No automations scheduled yet. Create one above or tell JARVIS in chat.</p>
            ) : (
              automations.map((rule) => (
                <div key={rule.id} className="settings-card automation-card">
                  <div className="contact-row" style={{ background: 'transparent', border: 'none', padding: 0 }}>
                    <div className="contact-info">
                      <strong>{rule.name} ({rule.enabled ? 'ACTIVE' : 'PAUSED'})</strong>
                      <span>
                        {rule.schedule_type === 'daily_time'
                          ? `Daily at ${rule.daily_time}`
                          : `Every ${rule.interval_minutes} min`}
                        {' · '}Next: {rule.next_run_at}
                      </span>
                    </div>
                    <div className="contact-actions">
                      <button
                        type="button"
                        className="draft-btn draft-btn--confirm"
                        disabled={runningAutoId === rule.id}
                        onClick={() => handleRunAutomationNow(rule.id)}
                      >
                        {runningAutoId === rule.id ? 'Running...' : 'Run Now'}
                      </button>
                      <button
                        type="button"
                        className="header-action-btn"
                        onClick={() => handleToggleAutomation(rule.id)}
                      >
                        {rule.enabled ? 'Pause' : 'Enable'}
                      </button>
                      <button
                        type="button"
                        className="draft-btn draft-btn--cancel"
                        onClick={() => handleDeleteAutomation(rule.id)}
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                  <p className="panel-muted" style={{ marginTop: 8 }}>{rule.prompt}</p>
                  {rule.last_reply && (
                    <div className="automation-last-reply">
                      Last ({rule.last_status} @ {rule.last_run_at}): {rule.last_reply}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </section>
      );
    }

    if (activeTab === 'notes') {
      return (
        <section className="panel-view">
          <h2>Notes &amp; To-Do Tasks</h2>
          <div className="productivity-grid">
            <div className="settings-card">
              <h3>To-Do List</h3>
              <form className="inline-add-form" onSubmit={handleAddTodoSubmit}>
                <input
                  type="text"
                  placeholder="Add a new task..."
                  value={todoInput}
                  onChange={(e) => setTodoInput(e.target.value)}
                />
                <button type="submit" className="header-action-btn">Add Task</button>
              </form>
              <div className="contacts-list">
                {todos.length === 0 ? (
                  <p className="panel-muted">No tasks yet. Add one here or ask JARVIS!</p>
                ) : (
                  todos.map((t) => (
                    <div key={t.id} className="contact-row">
                      <label className="setting-toggle">
                        <input
                          type="checkbox"
                          checked={Boolean(t.done)}
                          onChange={() => handleToggleTodo(t.id)}
                        />
                        <span className={t.done ? 'todo-done' : ''}>{t.task}</span>
                      </label>
                      <button
                        type="button"
                        className="draft-btn draft-btn--cancel"
                        onClick={() => handleDeleteTodo(t.id)}
                      >
                        Delete
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="settings-card">
              <h3>Saved Notes</h3>
              <form className="note-form" onSubmit={handleAddNoteSubmit}>
                <input
                  type="text"
                  placeholder="Title (optional)"
                  value={noteForm.title}
                  onChange={(e) => setNoteForm((p) => ({ ...p, title: e.target.value }))}
                />
                <input
                  type="text"
                  placeholder="Write a note..."
                  value={noteForm.content}
                  onChange={(e) => setNoteForm((p) => ({ ...p, content: e.target.value }))}
                />
                <button type="submit" className="header-action-btn">Save Note</button>
              </form>
              <div className="contacts-list">
                {notes.length === 0 ? (
                  <p className="panel-muted">No saved notes yet.</p>
                ) : (
                  notes.map((n) => (
                    <div key={n.id} className="contact-row">
                      <div className="contact-info">
                        <strong>{n.title}</strong>
                        <span>{n.content}</span>
                      </div>
                      <button
                        type="button"
                        className="draft-btn draft-btn--cancel"
                        onClick={() => handleDeleteNote(n.id)}
                      >
                        Delete
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        </section>
      );
    }

    if (activeTab === 'history') {
      return (
        <section className="panel-view">
          <h2>Conversation History</h2>
          {sessions.length === 0 ? (
            <p className="panel-muted">No recorded conversations yet.</p>
          ) : (
            <div className="history-grid">
              {sessions.map((sess) => (
                <button
                  key={sess.session_id}
                  type="button"
                  className="history-card"
                  onClick={() => handleSelectSession(sess.session_id)}
                >
                  <div className="history-card-title">{sess.title}</div>
                  <div className="history-card-meta">
                    <span>{sess.message_count} messages</span>
                    <span>{new Date(sess.updated_at).toLocaleString()}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>
      );
    }

    if (activeTab === 'favorites') {
      return (
        <section className="panel-view">
          <h2>Favorite Commands</h2>
          <p className="panel-muted">Click any command below to run it immediately with JARVIS.</p>
          <div className="favorites-list">
            {favorites.map((cmd, idx) => (
              <div key={idx} className="favorite-row">
                <button type="button" className="favorite-run" onClick={() => handleSend(cmd)}>
                  ★ {cmd}
                </button>
                <button
                  type="button"
                  className="favorite-remove"
                  onClick={() => setFavorites((prev) => prev.filter((_, i) => i !== idx))}
                >
                  Remove
                </button>
              </div>
            ))}
          </div>
        </section>
      );
    }

    if (activeTab === 'settings') {
      return (
        <section className="panel-view">
          <h2>JARVIS Settings &amp; Diagnostics</h2>
          <div className="settings-card">
            <div className="deck-header">
              <h3>Laptop Permissions &amp; Full Computer Access</h3>
              <button type="button" className="header-action-btn" onClick={handleGrantAllAccess}>
                Grant All Access
              </button>
            </div>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={executeActions}
                onChange={(e) => setExecuteActions(e.target.checked)}
              />
              <span>Live Execution Enabled (run computer actions immediately)</span>
            </label>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={permissions.all_drives_access}
                onChange={(e) => handleTogglePermission('all_drives_access', e.target.checked)}
              />
              <span>All Drives &amp; Filesystem Access (C:, D:, search, archives, rename/move/delete)</span>
            </label>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={permissions.process_service_control}
                onChange={(e) => handleTogglePermission('process_service_control', e.target.checked)}
              />
              <span>Apps, Processes &amp; Windows Services Control</span>
            </label>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={permissions.ui_input_control}
                onChange={(e) => handleTogglePermission('ui_input_control', e.target.checked)}
              />
              <span>UI Screen Inspection, Mouse Clicks &amp; Keyboard Control</span>
            </label>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={permissions.system_hardware_control}
                onChange={(e) => handleTogglePermission('system_hardware_control', e.target.checked)}
              />
              <span>Hardware, Bluetooth, Wi-Fi, Registry &amp; Startup/Env Control</span>
            </label>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={permissions.shell_access}
                onChange={(e) => handleTogglePermission('shell_access', e.target.checked)}
              />
              <span>PowerShell &amp; WinGet Package Installer Access</span>
            </label>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={permissions.allow_admin_elevation}
                onChange={(e) => handleTogglePermission('allow_admin_elevation', e.target.checked)}
              />
              <span>Allow Administrator UAC Elevation Prompts</span>
            </label>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={confirmBeforeSend}
                onChange={(e) => setConfirmBeforeSend(e.target.checked)}
              />
              <span>Require draft confirmation before sending WhatsApp/Email messages</span>
            </label>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={speakReplies}
                onChange={(e) => setSpeakReplies(e.target.checked)}
              />
              <span>Speak JARVIS replies aloud (browser Speech Synthesis)</span>
            </label>
            <label className="setting-toggle">
              <input
                type="checkbox"
                checked={handsFreeVoice}
                onChange={(e) => {
                  const next = e.target.checked;
                  setHandsFreeVoice(next);
                  if (next) setSpeakReplies(true);
                }}
              />
              <span>Hands-free voice mode (auto-send voice commands &amp; speak replies)</span>
            </label>
            <div className="deck-header" style={{ marginTop: 12 }}>
              <label className="setting-toggle">
                <input
                  type="checkbox"
                  checked={Boolean(bgVoiceStatus?.background_enabled)}
                  onChange={(e) => handleToggleBgVoice(e.target.checked)}
                />
                <span>
                  Always-On OS Background Voice (&quot;Hey JARVIS&quot; works even when browser is closed ·{' '}
                  <strong>{bgVoiceStatus?.running ? 'LISTENING' : 'STOPPED'}</strong>)
                </span>
              </label>
              <button
                type="button"
                className="header-action-btn"
                onClick={() => speakAloud('JARVIS background voice system is online, sir.')}
              >
                Test PC Voice
              </button>
            </div>
            {bgVoiceStatus?.last_heard && (
              <p className="muted-note">
                Last background wake phrase: &quot;{bgVoiceStatus.last_heard}&quot; (Triggers: {bgVoiceStatus.trigger_count || 0})
              </p>
            )}
            {bgVoiceStatus?.last_error && <p className="error-text">{bgVoiceStatus.last_error}</p>}
          </div>

          <div className="settings-card">
            <h3>Groq Model Status</h3>
            <p>
              <strong>Active Model:</strong> {modelsInfo?.active_model || backendHealth?.active_model || 'Unknown'}
            </p>
            <p>
              <strong>API Key Configured:</strong> {modelsInfo?.groq_configured ? 'Yes' : 'No (add GROQ_API_KEY in backend/.env)'}
            </p>
            {modelsInfo?.error && <p className="error-text">{modelsInfo.error}</p>}
            {Array.isArray(modelsInfo?.available_models) && modelsInfo.available_models.length > 0 && (
              <div className="model-tags">
                {modelsInfo.available_models.map((m) => (
                  <span key={m} className="model-tag">{m}</span>
                ))}
              </div>
            )}
          </div>

          {capabilities && (
            <div className="settings-card">
              <h3>Subsystem Readiness</h3>
              <p>AI Core: {capabilities.ai?.configured ? 'Ready' : 'Needs GROQ_API_KEY'}</p>
              <p>Local Automation: {capabilities.automation?.enabled ? 'Enabled' : 'Disabled'}</p>
              <p>Voice (Web Speech): {capabilities.voice?.frontend_web_speech_supported ? 'Supported' : 'Unavailable'}</p>
              <p>Vision (Phase 6): {capabilities.vision?.note}</p>
            </div>
          )}

          <div className="settings-card">
            <div className="deck-header">
              <h3>Laptop Hardware &amp; System Control Deck</h3>
              <button type="button" className="header-action-btn" onClick={handleRefreshTelemetry}>
                Refresh Telemetry
              </button>
            </div>

            {laptopTelemetry?.ok ? (
              <div className="telemetry-grid">
                <div className="telemetry-stat">
                  <span className="telemetry-label">CPU Load</span>
                  <strong>{laptopTelemetry.cpu_percent ?? '--'}%</strong>
                </div>
                <div className="telemetry-stat">
                  <span className="telemetry-label">RAM Free / Total</span>
                  <strong>
                    {laptopTelemetry.ram_free_gb ?? '--'} / {laptopTelemetry.ram_total_gb ?? '--'} GB
                  </strong>
                </div>
                <div className="telemetry-stat">
                  <span className="telemetry-label">Battery</span>
                  <strong>
                    {laptopTelemetry.battery_percent !== null && laptopTelemetry.battery_percent !== undefined
                      ? `${laptopTelemetry.battery_percent}%`
                      : 'AC / N/A'}
                  </strong>
                </div>
                <div className="telemetry-stat">
                  <span className="telemetry-label">Wi-Fi SSID</span>
                  <strong>{laptopTelemetry.wifi_ssid || 'Disconnected'}</strong>
                </div>
                {Array.isArray(laptopTelemetry.drives) &&
                  laptopTelemetry.drives.map((drv) => (
                    <div key={drv.DeviceID} className="telemetry-stat">
                      <span className="telemetry-label">Drive {drv.DeviceID}</span>
                      <strong>
                        {drv.free_gb} / {drv.total_gb} GB Free
                      </strong>
                    </div>
                  ))}
              </div>
            ) : (
              <p className="muted-note">
                {laptopTelemetry?.error || 'Loading live hardware telemetry...'}
              </p>
            )}

            <div className="laptop-controls-row">
              <label className="brightness-control">
                <span>Brightness: {brightnessLevel}%</span>
                <input
                  type="range"
                  min="0"
                  max="100"
                  value={brightnessLevel}
                  onChange={(e) => setBrightnessLevel(Number(e.target.value))}
                />
              </label>
              <button
                type="button"
                className="header-action-btn"
                onClick={() => handleLaptopAction('brightness', String(brightnessLevel))}
              >
                Set Brightness
              </button>
              <button type="button" className="header-action-btn" onClick={() => handleLaptopAction('volume_down')}>
                Vol -
              </button>
              <button type="button" className="header-action-btn" onClick={() => handleLaptopAction('mute')}>
                Mute
              </button>
              <button type="button" className="header-action-btn" onClick={() => handleLaptopAction('volume_up')}>
                Vol +
              </button>
              <button type="button" className="header-action-btn" onClick={() => handleLaptopAction('play_pause')}>
                Play / Pause
              </button>
            </div>

            <div className="macro-grid">
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('open_setting', 'wifi')}>
                Wi-Fi Settings
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('open_setting', 'bluetooth')}>
                Bluetooth Settings
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('bluetooth_on')}>
                Bluetooth On
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('bluetooth_off')}>
                Bluetooth Off
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('open_setting', 'display')}>
                Display
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('open_setting', 'sound')}>
                Sound
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('open_setting', 'battery')}>
                Battery
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('open_setting', 'storage')}>
                Storage
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('open_setting', 'updates')}>
                Windows Update
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('open_app', 'task manager')}>
                Task Manager
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('open_app', 'file explorer')}>
                File Explorer
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('screenshot')}>
                Screenshot
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('empty_recycle_bin')}>
                Empty Recycle Bin
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('toggle_dark_mode')}>
                Dark / Light Mode
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('cleanup_temp')}>
                Clean Temp Files
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('flush_dns')}>
                Flush DNS
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('minimize_all')}>
                Show Desktop
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('power_plan', 'high_performance')}>
                High Performance
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('power_plan', 'power_saver')}>
                Power Saver
              </button>
              <button type="button" className="macro-btn" onClick={() => handleLaptopAction('lock')}>
                Lock PC
              </button>
            </div>

            {laptopFeedback && <p className="automation-last-reply">{laptopFeedback}</p>}

            {Array.isArray(laptopTelemetry?.top_processes) && laptopTelemetry.top_processes.length > 0 && (
              <div className="process-list">
                <h4>Top Running Processes</h4>
                {laptopTelemetry.top_processes.map((proc) => (
                  <div key={`${proc.name}-${proc.pid}`} className="contact-row">
                    <div className="contact-info">
                      <strong>{proc.name}</strong>
                      <span>
                        PID {proc.pid} · {proc.ram_mb} MB
                      </span>
                    </div>
                    <button
                      type="button"
                      className="draft-btn draft-btn--cancel"
                      onClick={() => handleLaptopAction('close_app', proc.name)}
                    >
                      Close
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="settings-card">
            <h3>Messaging Contacts (Add · Edit · Delete)</h3>
            <form className="contact-form" onSubmit={handleSaveContactSubmit}>
              <input
                type="text"
                placeholder="Name (e.g. Rahul)"
                value={contactForm.name}
                onChange={(e) => setContactForm((p) => ({ ...p, name: e.target.value }))}
              />
              <input
                type="text"
                placeholder="Phone (+91...)"
                value={contactForm.phone}
                onChange={(e) => setContactForm((p) => ({ ...p, phone: e.target.value }))}
              />
              <input
                type="email"
                placeholder="Email (optional)"
                value={contactForm.email}
                onChange={(e) => setContactForm((p) => ({ ...p, email: e.target.value }))}
              />
              <button type="submit" className="header-action-btn">Add Contact</button>
            </form>
            {contacts.length > 0 && (
              <div className="contacts-list">
                {contacts.map((c) => (
                  <div key={c.name} className="contact-row">
                    {editingContactName === c.name ? (
                      <form className="contact-edit-form" onSubmit={handleSaveEditContact}>
                        <input
                          type="text"
                          value={editContactForm.newName}
                          onChange={(e) => setEditContactForm((p) => ({ ...p, newName: e.target.value }))}
                          placeholder="Name"
                        />
                        <input
                          type="text"
                          value={editContactForm.phone}
                          onChange={(e) => setEditContactForm((p) => ({ ...p, phone: e.target.value }))}
                          placeholder="Phone"
                        />
                        <input
                          type="email"
                          value={editContactForm.email}
                          onChange={(e) => setEditContactForm((p) => ({ ...p, email: e.target.value }))}
                          placeholder="Email"
                        />
                        <button type="submit" className="draft-btn draft-btn--confirm">Save</button>
                        <button
                          type="button"
                          className="draft-btn draft-btn--cancel"
                          onClick={() => setEditingContactName(null)}
                        >
                          Cancel
                        </button>
                      </form>
                    ) : (
                      <>
                        <div className="contact-info">
                          <strong>{c.name}</strong>
                          <span>{[c.phone, c.email].filter(Boolean).join(' · ') || 'No number/email'}</span>
                        </div>
                        <div className="contact-actions">
                          <button
                            type="button"
                            className="header-action-btn"
                            onClick={() => handleStartEditContact(c)}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="draft-btn draft-btn--cancel"
                            onClick={() => handleDeleteContact(c.name)}
                          >
                            Delete
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      );
    }

    if (activeTab === 'training') {
      const pc = trainingSummary?.pc_profile || {};
      const stats = trainingSummary?.stats || {};
      const rules = trainingSummary?.rules || [];
      const examples = trainingSummary?.examples || [];
      return (
        <section className="panel-view">
          <div className="deck-header">
            <h2>JARVIS Adaptive Training Center</h2>
            <div className="contact-actions">
              <button type="button" className="header-action-btn" onClick={handleScanTraining}>
                Scan &amp; Train on My PC
              </button>
              <button type="button" className="header-action-btn" onClick={handleExportTraining}>
                Export JSONL ({examples.length + rules.length})
              </button>
            </div>
          </div>

          {trainStatus && <p className="automation-last-reply">{trainStatus}</p>}

          <div className="settings-card">
            <h3>Learned PC Knowledge &amp; Stats</h3>
            <div className="telemetry-grid">
              <div className="telemetry-stat">
                <span className="telemetry-label">Custom Rules</span>
                <strong>{stats.rules_count ?? 0}</strong>
              </div>
              <div className="telemetry-stat">
                <span className="telemetry-label">Trained Feedback</span>
                <strong>{stats.examples_count ?? 0}</strong>
              </div>
              <div className="telemetry-stat">
                <span className="telemetry-label">Indexed PC Apps</span>
                <strong>{pc.installed_app_count ?? 0}</strong>
              </div>
              <div className="telemetry-stat">
                <span className="telemetry-label">Saved Contacts</span>
                <strong>{(pc.contacts || []).length}</strong>
              </div>
            </div>
            {Array.isArray(pc.sample_apps) && pc.sample_apps.length > 0 && (
              <p className="muted-note">Apps known: {pc.sample_apps.slice(0, 10).join(', ')}</p>
            )}
          </div>

          <div className="settings-card">
            <h3>Teach Custom Voice / Text Shortcut</h3>
            <p className="muted-note">
              You can also train inline in chat: &quot;When I say study mode, open VS Code&quot; or &quot;train: good night -&gt; lock pc&quot;.
            </p>
            <form className="contact-form" onSubmit={handleAddTrainRule}>
              <input
                type="text"
                placeholder="When I say... (e.g. study mode)"
                value={trainRuleForm.phrase}
                onChange={(e) => setTrainRuleForm((p) => ({ ...p, phrase: e.target.value }))}
              />
              <input
                type="text"
                placeholder="Execute command (e.g. open vs code)"
                value={trainRuleForm.actionPrompt}
                onChange={(e) => setTrainRuleForm((p) => ({ ...p, actionPrompt: e.target.value }))}
              />
              <input
                type="text"
                placeholder="Or fixed reply (optional)"
                value={trainRuleForm.reply}
                onChange={(e) => setTrainRuleForm((p) => ({ ...p, reply: e.target.value }))}
              />
              <button type="submit" className="header-action-btn">Teach Rule</button>
            </form>

            {rules.length > 0 && (
              <div className="contacts-list">
                {rules.map((r) => (
                  <div key={r.id} className="contact-row">
                    <div className="contact-info">
                      <strong>&quot;{r.phrase}&quot;</strong>
                      <span>
                        {r.action_prompt || r.reply} · Used {r.hits || 0} time(s)
                      </span>
                    </div>
                    <button
                      type="button"
                      className="draft-btn draft-btn--cancel"
                      onClick={() => handleDeleteTrainRule(r.id)}
                    >
                      Delete
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="settings-card">
            <h3>Feedback &amp; Corrections History</h3>
            {examples.length === 0 ? (
              <p className="muted-note">Use 👍 or 👎 on any JARVIS reply in 01 CONSOLE to train preferences &amp; fixes.</p>
            ) : (
              <div className="contacts-list">
                {examples.map((ex) => (
                  <div key={ex.id} className="contact-row">
                    <div className="contact-info">
                      <strong>
                        [{ex.rating}] {ex.user_prompt}
                      </strong>
                      <span>{ex.assistant_reply}</span>
                    </div>
                    <button
                      type="button"
                      className="draft-btn draft-btn--cancel"
                      onClick={() => handleDeleteTrainExample(ex.id)}
                    >
                      Delete
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      );
    }

    if (activeTab === 'about') {
      return (
        <section className="panel-view">
          <h2>About JARVIS</h2>
          <div className="settings-card">
            <p>
              <strong>JARVIS</strong> is a modular personal AI assistant built with React, Vite, FastAPI,
              and Groq LLM, designed to combine natural conversation, bilingual English/Hindi support,
              persistent memory, and safe computer/browser automation.
            </p>
            <ul>
              <li>AI Core: Groq multi-step tool-calling agent with automatic model-404 fallback</li>
              <li>Full Laptop Control: Launch/close any Windows app, files/folders/drives, window focus, keyboard/clipboard, brightness, volume, screenshots &amp; PowerShell</li>
              <li>WhatsApp &amp; Contacts: Send by contact name or number, add/edit/delete contacts, voice/video calls, pin/archive/mute/clear/delete chats, and send files</li>
              <li>Vision &amp; Web: Windows WinRT OCR screen &amp; image reading, webpage summarization, and live weather</li>
              <li>Productivity &amp; Voice: Persistent alarms/timers, Notes &amp; To-Do lists, session memory, and hands-free browser voice</li>
            </ul>
          </div>
        </section>
      );
    }

    return (
      <div className="hud-console-grid">
        <Sidebar
          status={backendHealth?.status === 'ok' ? 'online' : 'offline'}
          isThinking={isThinking}
          isListening={isListening}
          isSpeaking={isSpeaking}
          telemetry={laptopTelemetry}
          sessions={sessions}
          currentSessionId={sessionId}
          onSelectSession={handleSelectSession}
          onQuickCommand={handleSend}
        />

        <section className="hud-comms-pane">
          <div className="hud-panel-tag">COMMS // TACTICAL STREAM</div>
          <ChatBox
            messages={messages}
            isThinking={isThinking}
            onPinFavorite={handlePinFavorite}
            onRateReply={handleRateReply}
            ratedMessages={ratedMessages}
            handledDrafts={handledDrafts}
            onConfirmDraft={handleConfirmDraft}
            onCancelDraft={handleCancelDraft}
          />

          <InputBar
            value={input}
            onChange={setInput}
            onSend={handleSend}
            disabled={isThinking}
            language={language}
            isListening={isListening}
            onToggleVoice={handleToggleVoice}
          />
        </section>
      </div>
    );
  };

  return (
    <div className="hud-shell">
      <Header
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        sessionTitle={sessionTitle}
        backendHealth={backendHealth}
        availableModels={modelsInfo?.available_models || []}
        onSelectModel={handleSelectModel}
        onClearMemory={handleClearMemory}
        onNewChat={handleNewChat}
        language={language}
        onChangeLanguage={setLanguage}
        wakeWordActive={wakeWordActive}
        onToggleWakeWord={handleToggleWakeWord}
        speakReplies={speakReplies}
        onToggleSpeak={() => setSpeakReplies((s) => !s)}
        sfxEnabled={sfxEnabled}
        onToggleSfx={() => {
          const next = !sfxEnabled;
          setSfxEnabled(next);
          if (next) playHudChime('boot', true);
        }}
      />
      <main className="hud-stage">{renderMainContent()}</main>
    </div>
  );
}
