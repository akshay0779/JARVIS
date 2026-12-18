const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const errBody = await response.json();
      detail = errBody.detail || errBody.error || detail;
    } catch {
      // keep default HTTP status message
    }
    throw new Error(detail);
  }

  return response.json();
}

export function getHealth() {
  return request('/health');
}

export function getModels() {
  return request('/models');
}

export function getCapabilities() {
  return request('/capabilities');
}

export function sendChatMessage({
  message,
  sessionId = 'default',
  language = 'en',
  executeActions = true,
  confirmBeforeSend = false,
}) {
  return request('/chat', {
    method: 'POST',
    body: JSON.stringify({
      message,
      session_id: sessionId,
      language,
      execute_actions: executeActions,
      confirm_before_send: confirmBeforeSend,
    }),
  });
}

export function clearMemory(sessionId = null) {
  return request('/clear-memory', {
    method: 'POST',
    body: JSON.stringify(sessionId ? { session_id: sessionId } : {}),
  });
}

export function getHistory() {
  return request('/history');
}

export function getHistorySession(sessionId) {
  return request(`/history/${encodeURIComponent(sessionId)}`);
}

export function getContacts() {
  return request('/contacts');
}

export function saveContact({ name, phone = '', email = '' }) {
  return request('/contacts', {
    method: 'POST',
    body: JSON.stringify({ name, phone, email }),
  });
}

export function editContact(currentName, { newName = '', phone = '', email = '' }) {
  return request(`/contacts/${encodeURIComponent(currentName)}`, {
    method: 'PUT',
    body: JSON.stringify({ new_name: newName, phone, email }),
  });
}

export function deleteContact(nameOrPhone) {
  return request(`/contacts/${encodeURIComponent(nameOrPhone)}`, {
    method: 'DELETE',
  });
}

export function confirmMessage(draftId) {
  return request(`/messages/${encodeURIComponent(draftId)}/confirm`, {
    method: 'POST',
  });
}

export function cancelMessage(draftId) {
  return request(`/messages/${encodeURIComponent(draftId)}/cancel`, {
    method: 'POST',
  });
}

export function getProductivity() {
  return request('/productivity');
}

export function createNote({ title, content }) {
  return request('/notes', {
    method: 'POST',
    body: JSON.stringify({ title, content }),
  });
}

export function deleteNote(itemId) {
  return request(`/notes/${encodeURIComponent(itemId)}`, {
    method: 'DELETE',
  });
}

export function createTodo({ task, due = '' }) {
  return request('/todos', {
    method: 'POST',
    body: JSON.stringify({ task, due }),
  });
}

export function toggleTodo(itemId) {
  return request(`/todos/${encodeURIComponent(itemId)}/toggle`, {
    method: 'POST',
  });
}

export function deleteTodo(itemId) {
  return request(`/todos/${encodeURIComponent(itemId)}`, {
    method: 'DELETE',
  });
}

export function getAutomations() {
  return request('/automations');
}

export function createAutomation({ name, prompt, scheduleType, intervalMinutes, dailyTime }) {
  return request('/automations', {
    method: 'POST',
    body: JSON.stringify({
      name,
      prompt,
      schedule_type: scheduleType,
      interval_minutes: Number(intervalMinutes) || 60,
      daily_time: dailyTime || '08:00',
    }),
  });
}

export function toggleAutomation(ruleId) {
  return request(`/automations/${encodeURIComponent(ruleId)}/toggle`, {
    method: 'POST',
  });
}

export function runAutomationNow(ruleId) {
  return request(`/automations/${encodeURIComponent(ruleId)}/run`, {
    method: 'POST',
  });
}

export function deleteAutomation(ruleId) {
  return request(`/automations/${encodeURIComponent(ruleId)}`, {
    method: 'DELETE',
  });
}

export function getLaptopTelemetry(force = false) {
  return request(force ? '/laptop/telemetry?force=true' : '/laptop/telemetry');
}

export function runLaptopAction({ action, value = null }) {
  return request('/laptop/action', {
    method: 'POST',
    body: JSON.stringify({ action, value }),
  });
}

export function selectModel(model) {
  return request('/models/select', {
    method: 'POST',
    body: JSON.stringify({ model }),
  });
}

export function getPermissions() {
  return request('/permissions');
}

export function updatePermissions(permissions) {
  return request('/permissions', {
    method: 'POST',
    body: JSON.stringify(permissions),
  });
}

export function getVoiceStatus() {
  return request('/voice/status');
}

export function toggleBackgroundVoice(enabled) {
  return request('/voice/background', {
    method: 'POST',
    body: JSON.stringify({ enabled }),
  });
}

export function speakAloud(text) {
  return request('/voice/speak', {
    method: 'POST',
    body: JSON.stringify({ text }),
  });
}

export function getTrainingSummary() {
  return request('/training');
}

export function addTrainingRule({ phrase, actionPrompt = '', reply = '' }) {
  return request('/training/rule', {
    method: 'POST',
    body: JSON.stringify({ phrase, action_prompt: actionPrompt, reply }),
  });
}

export function deleteTrainingRule(ruleId) {
  return request(`/training/rule/${encodeURIComponent(ruleId)}`, {
    method: 'DELETE',
  });
}

export function recordTrainingFeedback({ userPrompt, assistantReply, rating = 'good', correction = '' }) {
  return request('/training/feedback', {
    method: 'POST',
    body: JSON.stringify({
      user_prompt: userPrompt,
      assistant_reply: assistantReply,
      rating,
      correction,
    }),
  });
}

export function deleteTrainingExample(exampleId) {
  return request(`/training/example/${encodeURIComponent(exampleId)}`, {
    method: 'DELETE',
  });
}

export function scanLaptopTraining() {
  return request('/training/scan', { method: 'POST' });
}

export function exportTrainingDataset() {
  return request('/training/export');
}
