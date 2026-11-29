/**
 * BEN AI Command Center — Main Client Application
 * Preserves full FastAPI backend, SSE streaming, session/memory management,
 * Phase 6-8 tools/workflows/sync, and PySide6 desktop companion hooks.
 */

import { BenVisualEngine } from '/static/js/ben-orb.js?v=20261129';
import { escapeHtml, renderMarkdown } from '/static/js/ben-markdown.js?v=20261129';

const API = {
  STATUS:          '/api/chat/status',
  STREAM:          '/api/chat/stream',
  HISTORY:         '/api/chat/history',
  CLEAR:           '/api/chat/clear',
  STOP:            '/api/chat/stop',
  CONFIG:          '/api/chat/config',
  PROFILE:         '/api/chat/profile',
  TOOLS:           '/api/chat/tools',
  DEVICES:         '/api/chat/devices',
  OPEN_APP:        '/api/chat/open_app',
  VOICE_MODE:      '/api/chat/start_voice_mode',
  VOICE_CONFIG:    '/api/chat/voice/config',
  VOICE_TOGGLE:    '/api/chat/voice/toggle',
  VOICE_STOP:      '/api/chat/voice/stop',
  SWITCH:          (id) => `/api/chat/switch/${id}`,
  MEMORIES:        '/api/memory/',
  MEMORY:          (id) => `/api/memory/${id}`,
  MEMORY_TOGGLE:   (id) => `/api/memory/${id}/toggle`,
  CONVERSATIONS:   '/api/memory/conversations/',
  CONVERSATION:    (id) => `/api/memory/conversations/${id}`,
  WORKFLOWS:       '/api/workflows/',
  WORKFLOW:        (id) => `/api/workflows/${id}`,
  WORKFLOW_RUN:    (id) => `/api/workflows/${id}/run`,
  WORKFLOW_PAUSE:  (id) => `/api/workflows/${id}/pause`,
  WORKFLOW_RESUME: (id) => `/api/workflows/${id}/resume`,
  WORKFLOW_SEED:   '/api/workflows/seed-defaults',
  MORNING_PLAN:    '/api/workflows/morning-planner',
  EVENING_REVIEW:  '/api/workflows/evening-review',
  PERF_ANALYSIS:   '/api/workflows/performance-analysis',
  SYNC_STATUS:     '/api/sync/status',
  SYNC_DEVICES:    '/api/sync/devices',
  SYNC_REGISTER:   '/api/sync/register-device',
  SYNC_REVOKE:     (id) => `/api/sync/revoke/${id}`,
  EXT_STATUS:      '/api/extension/status',
};

const VIEW_TITLES = {
  chat:     'Command Chat',
  projects: 'Projects & Workflows',
  memory:   'Core Memory Vault',
  tools:    'Tools & Integrations',
  settings: 'Settings',
  status:   'System Status',
};

// ── Core Application State ────────────────────────────────────────────────
const state = {
  activeView: 'chat',
  sessionId: null,
  currentModel: '',
  backendOnline: false,
  apiConfigured: false,
  isGenerating: false,
  isListening: false,
  ttsEnabled: true,
  autoSpeak: true,
  voiceRate: 175,
  currentAbort: null,
  attachments: [], // { name, size, content }
  sessions: [],
  memories: [],
  turns: [], // { role, content, userPrompt }
  activeRequestCount: 0,
};

// Keep desktop/app.py WebView JS bridge variables accessible on window
Object.defineProperty(window, 'ttsEnabled', {
  get: () => state.ttsEnabled,
  set: (v) => { state.ttsEnabled = Boolean(v); },
});
Object.defineProperty(window, 'isGenerating', {
  get: () => state.isGenerating,
  set: (v) => { state.isGenerating = Boolean(v); },
});
Object.defineProperty(window, 'currentAbort', {
  get: () => state.currentAbort,
  set: (v) => { state.currentAbort = v; },
});

// ── Visual Orb & Space Particle Engine ────────────────────────────────────
const visuals = new BenVisualEngine('space-canvas', 'ben-orb-canvas');
visuals.start();

function setCoreState(orbState, statusTextOverride = null) {
  visuals.setState(orbState);
  const hintEl = document.getElementById('composer-core-state');
  if (hintEl) hintEl.textContent = `BEN Core: ${statusTextOverride || orbState}`;
}

// ── Toast Notification ────────────────────────────────────────────────────
let toastTimer = null;
function showToast(message, type = '') {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = message;
  el.className = `show ${type}`.trim();
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.className = ''; }, 3200);
}

// ── Dynamic Viewport Height (Android / iPhone Soft Keyboard Safe) ─────────
function updateAppHeight() {
  const h = window.visualViewport ? window.visualViewport.height : window.innerHeight;
  document.documentElement.style.setProperty('--app-height', `${h}px`);
}
window.addEventListener('resize', updateAppHeight);
window.addEventListener('orientationchange', updateAppHeight);
if (window.visualViewport) {
  window.visualViewport.addEventListener('resize', updateAppHeight);
}
updateAppHeight();

// ── DOM References ────────────────────────────────────────────────────────
const shell = document.getElementById('os-shell');
const sidebar = document.getElementById('sidebar');
const backdrop = document.getElementById('sidebar-backdrop');
const welcomeScreen = document.getElementById('welcome-screen');
const messagesList = document.getElementById('messages-list');
const chatScroll = document.getElementById('chat-scroll');
const textarea = document.getElementById('chat-textarea');
const sendBtn = document.getElementById('send-btn');
const stopBtn = document.getElementById('stop-btn');
const micBtn = document.getElementById('mic-btn-chat');
const attachBtn = document.getElementById('attach-btn');
const fileInput = document.getElementById('chat-file-input');
const attachStrip = document.getElementById('attachments-strip');

// ── Navigation & Sidebar Controls ─────────────────────────────────────────
function closeMobileSidebar() {
  sidebar.classList.remove('mobile-open');
  backdrop.classList.remove('open');
}

function openMobileSidebar() {
  sidebar.classList.add('mobile-open');
  backdrop.classList.add('open');
}

document.getElementById('mobile-menu-btn')?.addEventListener('click', openMobileSidebar);
backdrop?.addEventListener('click', closeMobileSidebar);

document.getElementById('desktop-collapse-btn')?.addEventListener('click', () => {
  shell.classList.toggle('sidebar-collapsed');
  try {
    localStorage.setItem('ben_sidebar_collapsed', shell.classList.contains('sidebar-collapsed') ? '1' : '0');
  } catch {}
});

try {
  if (localStorage.getItem('ben_sidebar_collapsed') === '1') {
    shell.classList.add('sidebar-collapsed');
  }
} catch {}

function switchView(viewName) {
  state.activeView = viewName;
  document.querySelectorAll('.sidebar-nav-item').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.view === viewName);
  });
  document.getElementById('sidebar-status-btn')?.classList.toggle('active', viewName === 'status');
  document.querySelectorAll('.view-screen').forEach((sec) => {
    sec.classList.toggle('active', sec.id === `view-${viewName}`);
  });
  const titleEl = document.getElementById('topbar-view-title');
  if (titleEl) titleEl.textContent = VIEW_TITLES[viewName] || 'BEN OS';

  // Pause welcome orb canvas when hidden or in chat thread
  const welcomeVisible = viewName === 'chat' && welcomeScreen.style.display !== 'none';
  visuals.setOrbVisible(welcomeVisible);

  if (viewName === 'memory') loadMemoriesScreen();
  else if (viewName === 'projects') loadProjectsAndWorkflows();
  else if (viewName === 'tools') loadToolsScreen();
  else if (viewName === 'settings') loadSettingsScreen();
  else if (viewName === 'status') runTelemetryProbe();
}

document.querySelectorAll('[data-view]').forEach((el) => {
  el.addEventListener('click', () => {
    switchView(el.dataset.view);
    closeMobileSidebar();
  });
});

document.getElementById('brand-home')?.addEventListener('click', () => switchView('chat'));
document.getElementById('topbar-status-pill')?.addEventListener('click', () => switchView('status'));
document.getElementById('topbar-settings-btn')?.addEventListener('click', () => switchView('settings'));
document.getElementById('settings-open-memory-btn')?.addEventListener('click', () => switchView('memory'));

// ── Speech Synthesis (TTS) & Speech Recognition (STT) ─────────────────────
let selectedVoice = null;
function populateVoices() {
  if (!window.speechSynthesis) return;
  const voices = window.speechSynthesis.getVoices();
  selectedVoice =
    voices.find((v) => v.lang.includes('en-GB') || v.name.includes('Natural')) ||
    voices.find((v) => v.lang.startsWith('en')) ||
    voices[0] ||
    null;
}
if (window.speechSynthesis) {
  window.speechSynthesis.onvoiceschanged = populateVoices;
  populateVoices();
}

function updateTtsUi() {
  const btn = document.getElementById('tts-toggle-btn');
  const icon = document.getElementById('tts-icon');
  const label = document.getElementById('tts-label');
  if (btn) btn.classList.toggle('active', state.ttsEnabled);
  if (icon) icon.textContent = state.ttsEnabled ? '🔊' : '🔇';
  if (label) label.textContent = state.ttsEnabled ? 'Voice On' : 'Muted';
}

function speakJarvis(text) {
  if (!state.ttsEnabled || !window.speechSynthesis) return;
  window.speechSynthesis.cancel();
  const clean = String(text || '')
    .replace(/```[\s\S]*?```/g, 'Code block omitted.')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/[*_#>-]+/g, ' ')
    .trim();
  if (!clean) return;

  const utt = new SpeechSynthesisUtterance(clean);
  if (selectedVoice) utt.voice = selectedVoice;
  utt.rate = Math.max(0.6, Math.min(1.6, state.voiceRate / 175));
  utt.pitch = 0.98;
  utt.onstart = () => {
    document.getElementById('status-dot')?.classList.add('speaking');
    setCoreState('Generating', 'Speaking…');
  };
  utt.onend = () => {
    document.getElementById('status-dot')?.classList.remove('speaking');
    setCoreState(state.backendOnline ? 'Idle' : 'Offline');
  };
  window.speechSynthesis.speak(utt);
}

async function toggleTts() {
  state.ttsEnabled = !state.ttsEnabled;
  updateTtsUi();
  if (!state.ttsEnabled && window.speechSynthesis) {
    window.speechSynthesis.cancel();
  }
  showToast(state.ttsEnabled ? 'Voice output enabled.' : 'Voice output muted.', state.ttsEnabled ? 'success' : '');
  try {
    await fetch(API.VOICE_TOGGLE, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ muted: !state.ttsEnabled }),
    });
  } catch {}
}

document.getElementById('tts-toggle-btn')?.addEventListener('click', toggleTts);

let recognition = null;
const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SpeechRec) {
  recognition = new SpeechRec();
  recognition.continuous = false;
  recognition.interimResults = true;
  recognition.lang = 'en-US';

  recognition.onstart = () => {
    state.isListening = true;
    micBtn?.classList.add('listening');
    setCoreState('Listening');
    showToast('BEN listening…', 'success');
  };

  recognition.onresult = (evt) => {
    const transcript = Array.from(evt.results).map((r) => r[0].transcript).join('');
    textarea.value = transcript;
    resizeTextarea();
    updateSendBtn();
  };

  recognition.onerror = (evt) => {
    stopListening();
    if (evt.error !== 'aborted') {
      showToast(`Voice input error: ${evt.error}`, 'error');
    }
  };

  recognition.onend = () => {
    const prompt = textarea.value.trim();
    stopListening();
    if (prompt && !state.isGenerating) sendMessage();
  };
}

function stopListening() {
  state.isListening = false;
  micBtn?.classList.remove('listening');
  if (!state.isGenerating) {
    setCoreState(state.backendOnline ? 'Idle' : 'Offline');
  }
}

function toggleListening() {
  if (!recognition) {
    showToast('Speech recognition is unavailable in this browser.', 'error');
    return;
  }
  if (state.isListening) {
    recognition.stop();
  } else {
    try { recognition.start(); } catch {}
  }
}

micBtn?.addEventListener('click', toggleListening);
document.getElementById('orb-stage')?.addEventListener('click', toggleListening);

// Expose desktop bridge functions globally
window.updateTtsUi = updateTtsUi;
window.toggleListening = toggleListening;
window.speakJarvis = speakJarvis;

// ── Chat Input Helpers & File Attachments ─────────────────────────────────
function resizeTextarea() {
  textarea.style.height = '24px';
  textarea.style.height = `${Math.min(textarea.scrollHeight, 150)}px`;
}

function updateSendBtn() {
  const hasText = Boolean(textarea.value.trim());
  const hasFiles = state.attachments.length > 0;
  sendBtn.disabled = (!hasText && !hasFiles) || state.isGenerating;
}

window.resizeTextarea = resizeTextarea;
window.updateSendBtn = updateSendBtn;

textarea.addEventListener('input', () => {
  resizeTextarea();
  updateSendBtn();
});

textarea.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    if (!sendBtn.disabled) sendMessage();
  }
});

function renderAttachments() {
  if (state.attachments.length === 0) {
    attachStrip.classList.remove('has-files');
    attachStrip.innerHTML = '';
    return;
  }
  attachStrip.classList.add('has-files');
  attachStrip.innerHTML = state.attachments.map((f, idx) => `
    <span class="attach-chip">
      <span>${escapeHtml(f.name)}</span>
      <button type="button" data-rm-attach="${idx}" aria-label="Remove attachment">×</button>
    </span>
  `).join('');
}

attachStrip?.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-rm-attach]');
  if (!btn) return;
  const idx = Number(btn.dataset.rmAttach);
  state.attachments.splice(idx, 1);
  renderAttachments();
  updateSendBtn();
});

attachBtn?.addEventListener('click', () => fileInput?.click());
fileInput?.addEventListener('change', async (e) => {
  const files = Array.from(e.target.files || []);
  for (const file of files) {
    if (file.size > 200_000) {
      showToast(`${file.name} exceeds 200 KB text limit.`, 'error');
      continue;
    }
    try {
      const content = await file.text();
      state.attachments.push({ name: file.name, size: file.size, content });
    } catch {
      showToast(`Could not read ${file.name}.`, 'error');
    }
  }
  fileInput.value = '';
  renderAttachments();
  updateSendBtn();
});

// ── Chat Message Rendering, Copy & Regenerate ─────────────────────────────
function showConversationThread() {
  welcomeScreen.style.display = 'none';
  messagesList.style.display = 'flex';
  visuals.setOrbVisible(false);
}

function showWelcomeHero() {
  messagesList.innerHTML = '';
  messagesList.style.display = 'none';
  welcomeScreen.style.display = 'flex';
  visuals.setOrbVisible(state.activeView === 'chat');
  state.turns = [];
}

function createMessageElement(role, content, { isError = false, timestamp = null, userPrompt = null } = {}) {
  const row = document.createElement('div');
  row.className = `message-row ${role}`;

  const avatar = document.createElement('div');
  avatar.className = 'msg-avatar';
  avatar.textContent = role === 'user' ? 'U' : 'B';

  const stack = document.createElement('div');
  stack.className = 'msg-stack';

  const meta = document.createElement('div');
  meta.className = 'msg-meta';
  const dt = timestamp ? new Date(timestamp) : new Date();
  const timeStr = Number.isNaN(dt.getTime())
    ? ''
    : dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  meta.textContent = role === 'user' ? `You${timeStr ? ` · ${timeStr}` : ''}` : `BEN${timeStr ? ` · ${timeStr}` : ''}`;

  const bubble = document.createElement('div');
  bubble.className = `msg-bubble ${isError ? 'error' : ''}`.trim();
  bubble.innerHTML = role === 'ben' && !isError ? renderMarkdown(content) : escapeHtml(content).replace(/\n/g, '<br>');

  stack.appendChild(meta);
  stack.appendChild(bubble);

  if (role === 'ben' && !isError && content) {
    const actions = createAssistantActions(content, userPrompt);
    stack.appendChild(actions);
  }

  row.appendChild(avatar);
  row.appendChild(stack);
  return { row, stack, bubble };
}

function createAssistantActions(text, promptToRegen) {
  const actions = document.createElement('div');
  actions.className = 'msg-actions';

  const copyBtn = document.createElement('button');
  copyBtn.type = 'button';
  copyBtn.className = 'msg-action-btn';
  copyBtn.textContent = 'Copy';
  copyBtn.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(text);
      copyBtn.textContent = 'Copied';
      setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1600);
    } catch {
      showToast('Clipboard access blocked.', 'error');
    }
  });
  actions.appendChild(copyBtn);

  if (promptToRegen) {
    const regenBtn = document.createElement('button');
    regenBtn.type = 'button';
    regenBtn.className = 'msg-action-btn';
    regenBtn.textContent = 'Regenerate';
    regenBtn.addEventListener('click', () => {
      if (state.isGenerating) return;
      textarea.value = promptToRegen;
      resizeTextarea();
      updateSendBtn();
      sendMessage();
    });
    actions.appendChild(regenBtn);
  }

  const speakBtn = document.createElement('button');
  speakBtn.type = 'button';
  speakBtn.className = 'msg-action-btn';
  speakBtn.textContent = 'Speak';
  speakBtn.addEventListener('click', () => speakJarvis(text));
  actions.appendChild(speakBtn);

  return actions;
}

// Delegated handler for Copy Code Block buttons inside Markdown
messagesList.addEventListener('click', async (e) => {
  const btn = e.target.closest('[data-copy-code]');
  if (!btn) return;
  const wrap = btn.closest('.code-block-wrap');
  const codeEl = wrap?.querySelector('code');
  if (!codeEl) return;
  try {
    await navigator.clipboard.writeText(codeEl.textContent || '');
    btn.textContent = 'Copied';
    setTimeout(() => { btn.textContent = 'Copy'; }, 1500);
  } catch {
    showToast('Could not copy code block.', 'error');
  }
});

// ── Streaming Message Generation ──────────────────────────────────────────
async function sendMessage() {
  const typed = textarea.value.trim();
  const hasFiles = state.attachments.length > 0;
  if ((!typed && !hasFiles) || state.isGenerating) return;

  let displayText = typed || `Analyzed ${state.attachments.length} attached file(s).`;
  let outboundPrompt = typed;
  if (hasFiles) {
    const fileContext = state.attachments
      .map((f) => `[Attached file: ${f.name}]\n\`\`\`\n${f.content.slice(0, 8000)}\n\`\`\``)
      .join('\n\n');
    displayText = `${typed ? typed + '\n' : ''}[Attached: ${state.attachments.map((f) => f.name).join(', ')}]`;
    outboundPrompt = `${typed ? typed + '\n\n' : 'Please inspect the attached file(s):\n\n'}${fileContext}`.slice(0, 31500);
    state.attachments = [];
    renderAttachments();
  }

  textarea.value = '';
  resizeTextarea();
  updateSendBtn();

  showConversationThread();
  const userEl = createMessageElement('user', displayText);
  messagesList.appendChild(userEl.row);
  chatScroll.scrollTop = chatScroll.scrollHeight;

  state.isGenerating = true;
  sendBtn.disabled = true;
  stopBtn.classList.add('visible');
  setCoreState('Thinking', 'Thinking…');

  // Create streaming BEN assistant placeholder
  const benEl = createMessageElement('ben', '');
  const cursor = document.createElement('span');
  cursor.className = 'stream-cursor';
  benEl.bubble.appendChild(cursor);
  messagesList.appendChild(benEl.row);
  chatScroll.scrollTop = chatScroll.scrollHeight;

  state.currentAbort = new AbortController();
  let accumulated = '';
  let renderPending = false;

  const flushRender = (withCursor) => {
    benEl.bubble.innerHTML = renderMarkdown(accumulated);
    if (withCursor) benEl.bubble.appendChild(cursor);
    chatScroll.scrollTop = chatScroll.scrollHeight;
    renderPending = false;
  };

  try {
    const resp = await fetch(API.STREAM, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: outboundPrompt }),
      signal: state.currentAbort.signal,
    });

    if (!resp.ok) {
      const errData = await resp.json().catch(() => ({ detail: resp.statusText }));
      throw new Error(errData.detail || `HTTP ${resp.status}`);
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';

      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        const raw = line.slice(6).trim();
        if (!raw) continue;

        let evt;
        try { evt = JSON.parse(raw); } catch { continue; }

        if (evt.type === 'token') {
          if (accumulated.length === 0) setCoreState('Generating', 'Generating…');
          accumulated += evt.text;
          if (!renderPending) {
            renderPending = true;
            requestAnimationFrame(() => flushRender(true));
          }
        } else if (evt.type === 'done') {
          state.sessionId = evt.session_id || state.sessionId;
          flushRender(false);
          const finalContent = accumulated || '(No response)';
          benEl.stack.appendChild(createAssistantActions(finalContent, outboundPrompt));
          if (state.autoSpeak) speakJarvis(finalContent);
          refreshSidebarHistory();
          break;
        } else if (evt.type === 'cancelled') {
          flushRender(false);
          if (!accumulated) benEl.bubble.textContent = '(Generation stopped)';
          break;
        } else if (evt.type === 'error') {
          if (cursor.parentNode) cursor.remove();
          benEl.bubble.classList.add('error');
          benEl.bubble.textContent = `Error: ${evt.detail}`;
          setCoreState('Error');
          break;
        }
      }
    }
  } catch (err) {
    if (cursor.parentNode) cursor.remove();
    if (err.name === 'AbortError') {
      benEl.bubble.innerHTML = renderMarkdown(accumulated || '(Generation cancelled)');
    } else {
      benEl.bubble.classList.add('error');
      benEl.bubble.textContent = `Error: ${err.message}`;
      setCoreState('Error');
    }
  } finally {
    state.isGenerating = false;
    stopBtn.classList.remove('visible');
    updateSendBtn();
    if (visuals.state !== 'Error') {
      setCoreState(state.backendOnline ? 'Idle' : 'Offline');
    }
  }
}

window.sendMessage = sendMessage;
sendBtn?.addEventListener('click', sendMessage);

async function emergencyStopAll() {
  if (window.speechSynthesis) window.speechSynthesis.cancel();
  if (state.isListening && recognition) {
    try { recognition.stop(); } catch {}
  }
  if (state.currentAbort) state.currentAbort.abort();
  try { await fetch(API.STOP, { method: 'POST' }); } catch {}
  try { await fetch(API.VOICE_STOP, { method: 'POST' }); } catch {}
  state.isGenerating = false;
  stopBtn.classList.remove('visible');
  updateSendBtn();
  setCoreState(state.backendOnline ? 'Idle' : 'Offline');
  showToast('Generation & speech stopped.', '');
}

stopBtn?.addEventListener('click', emergencyStopAll);

// ── Welcome Suggestion Cards & Global Keyboard Shortcuts ──────────────────
document.querySelectorAll('.suggestion-card').forEach((card) => {
  card.addEventListener('click', () => {
    textarea.value = card.dataset.prompt || '';
    resizeTextarea();
    updateSendBtn();
    sendMessage();
  });
});

document.addEventListener('keydown', (e) => {
  if (e.ctrlKey && e.shiftKey && (e.key === 'V' || e.key === 'v')) {
    e.preventDefault();
    toggleListening();
  } else if (e.ctrlKey && e.shiftKey && e.key === 'Escape') {
    e.preventDefault();
    emergencyStopAll();
  } else if (e.key === 'Escape') {
    closeMobileSidebar();
  }
});

// ── Chat History, Search & New Chat ───────────────────────────────────────
document.getElementById('new-chat-btn')?.addEventListener('click', async () => {
  if (state.isGenerating) await emergencyStopAll();
  try {
    const res = await fetch(API.CLEAR, { method: 'POST' });
    const data = await res.json();
    state.sessionId = data.session_id;
    showWelcomeHero();
    switchView('chat');
    refreshSidebarHistory();
    showToast('Started a fresh session.', 'success');
  } catch {
    showToast('Could not initialize new session.', 'error');
  }
});

function renderSidebarHistory(filterText = '') {
  const list = document.getElementById('history-list');
  if (!list) return;
  const q = filterText.trim().toLowerCase();
  const filtered = q
    ? state.sessions.filter((s) => (s.title || 'Untitled').toLowerCase().includes(q) || s.id.toLowerCase().includes(q))
    : state.sessions;

  if (filtered.length === 0) {
    list.innerHTML = `<div style="padding:10px;font-size:12px;color:var(--muted-2);">${q ? 'No matching conversations.' : 'No saved sessions yet.'}</div>`;
    return;
  }

  list.innerHTML = filtered.map((s) => {
    const active = s.id === state.sessionId ? 'active' : '';
    const title = escapeHtml(s.title && s.title !== 'Untitled' ? s.title : `Session ${s.id.slice(0, 8)}`);
    return `
      <div class="history-item ${active}" data-session-id="${escapeHtml(s.id)}">
        <span class="history-item-title" title="${title}">${title}</span>
        <button type="button" class="history-item-del" data-del-session="${escapeHtml(s.id)}" title="Delete conversation">×</button>
      </div>
    `;
  }).join('');
}

async function refreshSidebarHistory() {
  try {
    const res = await fetch(API.CONVERSATIONS);
    if (!res.ok) return;
    state.sessions = await res.json();
    const searchEl = document.getElementById('search-sessions-input');
    renderSidebarHistory(searchEl ? searchEl.value : '');
  } catch {}
}

document.getElementById('search-sessions-input')?.addEventListener('input', (e) => {
  renderSidebarHistory(e.target.value);
});

document.getElementById('history-list')?.addEventListener('click', async (e) => {
  const delBtn = e.target.closest('[data-del-session]');
  if (delBtn) {
    e.stopPropagation();
    const sid = delBtn.dataset.delSession;
    await fetch(API.CONVERSATION(sid), { method: 'DELETE' });
    if (sid === state.sessionId) showWelcomeHero();
    await refreshSidebarHistory();
    showToast('Conversation deleted.', '');
    return;
  }

  const item = e.target.closest('[data-session-id]');
  if (!item) return;
  const sid = item.dataset.sessionId;
  await loadConversationSession(sid);
  switchView('chat');
  closeMobileSidebar();
});

async function loadConversationSession(sid) {
  try {
    await fetch(API.SWITCH(sid), { method: 'POST' });
    const res = await fetch(API.CONVERSATION(sid));
    if (!res.ok) return;
    const conv = await res.json();
    state.sessionId = conv.id || sid;
    renderLoadedMessages(conv.messages || []);
    renderSidebarHistory(document.getElementById('search-sessions-input')?.value || '');
  } catch {
    showToast('Failed to load session.', 'error');
  }
}

function renderLoadedMessages(messages) {
  if (!messages || messages.length === 0) {
    showWelcomeHero();
    return;
  }
  showConversationThread();
  messagesList.innerHTML = '';
  let lastUserText = null;
  for (const m of messages) {
    const role = m.role === 'user' ? 'user' : 'ben';
    if (role === 'user') lastUserText = m.content;
    const el = createMessageElement(role, m.content, {
      isError: Boolean(m.is_error),
      timestamp: m.timestamp,
      userPrompt: role === 'ben' ? lastUserText : null,
    });
    messagesList.appendChild(el.row);
  }
  chatScroll.scrollTop = chatScroll.scrollHeight;
}

// ── Backend Status Check ──────────────────────────────────────────────────
async function checkStatus() {
  const dots = [document.getElementById('status-dot'), document.getElementById('sidebar-status-dot')];
  const topText = document.getElementById('status-text');
  const sideLabel = document.getElementById('sidebar-status-label');
  const sideModel = document.getElementById('sidebar-model-label');
  const topModel = document.getElementById('topbar-model-name');

  try {
    const res = await fetch(API.STATUS);
    if (!res.ok) throw new Error('Offline');
    const data = await res.json();
    state.sessionId = data.session_id;
    state.currentModel = data.model || 'Unknown';
    state.apiConfigured = Boolean(data.key_configured);
    state.backendOnline = true;

    const dotClass = state.apiConfigured ? 'status-dot online' : 'status-dot';
    dots.forEach((d) => { if (d) d.className = dotClass; });

    const label = state.apiConfigured ? 'Online' : 'Key Required';
    if (topText) topText.textContent = label;
    if (sideLabel) sideLabel.textContent = state.apiConfigured ? 'System Online' : 'Unconfigured';
    if (sideModel) sideModel.textContent = state.currentModel;
    if (topModel) topModel.textContent = state.currentModel;

    if (!state.isGenerating && !state.isListening) {
      setCoreState('Idle');
    }
  } catch {
    state.backendOnline = false;
    dots.forEach((d) => { if (d) d.className = 'status-dot offline'; });
    if (topText) topText.textContent = 'Offline';
    if (sideLabel) sideLabel.textContent = 'Backend Offline';
    if (sideModel) sideModel.textContent = 'Disconnected';
    if (topModel) topModel.textContent = 'Offline';
    setCoreState('Offline');
  }
}

// ── MEMORY SCREEN ─────────────────────────────────────────────────────────
async function loadMemoriesScreen() {
  try {
    const res = await fetch(API.MEMORIES);
    state.memories = res.ok ? await res.json() : [];
    renderMemoryVault();
  } catch {
    showToast('Could not fetch memories.', 'error');
  }
}

function renderMemoryVault() {
  const container = document.getElementById('memory-vault-list');
  const badge = document.getElementById('memory-summary-badge');
  const q = (document.getElementById('memory-filter-input')?.value || '').trim().toLowerCase();
  const list = q
    ? state.memories.filter((m) => m.content.toLowerCase().includes(q) || m.category.toLowerCase().includes(q))
    : state.memories;

  if (badge) badge.textContent = `${state.memories.length} memories`;
  if (!container) return;
  if (list.length === 0) {
    container.innerHTML = `<div style="color:var(--muted-2);font-size:13px;padding:12px 0;">${q ? 'No memories match filter.' : 'No saved memories yet.'}</div>`;
    return;
  }

  container.innerHTML = list.map((m) => `
    <div class="item-tile" data-mem-id="${escapeHtml(m.id)}">
      <div class="item-tile-top">
        <span class="badge-pill ${m.active ? 'mint' : 'muted'}">${escapeHtml(m.category)} · ${m.active ? 'Active' : 'Paused'}</span>
        <div class="form-row">
          <button type="button" class="os-btn" style="padding:4px 9px;font-size:11px;" data-mem-toggle="${escapeHtml(m.id)}">${m.active ? 'Pause' : 'Activate'}</button>
          <button type="button" class="os-btn" style="padding:4px 9px;font-size:11px;" data-mem-edit="${escapeHtml(m.id)}">Edit</button>
          <button type="button" class="os-btn os-btn-danger" style="padding:4px 9px;font-size:11px;" data-mem-del="${escapeHtml(m.id)}">Delete</button>
        </div>
      </div>
      <div style="font-size:13.5px;color:var(--ink);line-height:1.5;">${escapeHtml(m.content)}</div>
    </div>
  `).join('');
}

document.getElementById('memory-filter-input')?.addEventListener('input', renderMemoryVault);
document.getElementById('refresh-memory-btn')?.addEventListener('click', loadMemoriesScreen);

document.getElementById('create-memory-form')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const input = document.getElementById('new-memory-text');
  const cat = document.getElementById('new-memory-cat').value;
  const content = input.value.trim();
  if (!content) return;
  const res = await fetch(API.MEMORIES, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ category: cat, content }),
  });
  if (res.ok) {
    input.value = '';
    showToast('Memory saved.', 'success');
    await loadMemoriesScreen();
  } else {
    showToast('Failed to save memory.', 'error');
  }
});

document.getElementById('memory-vault-list')?.addEventListener('click', async (e) => {
  const toggleBtn = e.target.closest('[data-mem-toggle]');
  if (toggleBtn) {
    await fetch(API.MEMORY_TOGGLE(toggleBtn.dataset.memToggle), { method: 'POST' });
    await loadMemoriesScreen();
    return;
  }
  const delBtn = e.target.closest('[data-mem-del]');
  if (delBtn) {
    await fetch(API.MEMORY(delBtn.dataset.memDel), { method: 'DELETE' });
    await loadMemoriesScreen();
    showToast('Memory deleted.', '');
    return;
  }
  const editBtn = e.target.closest('[data-mem-edit]');
  if (editBtn) {
    const id = editBtn.dataset.memEdit;
    const item = state.memories.find((m) => m.id === id);
    const updated = prompt('Edit memory:', item?.content || '');
    if (updated && updated.trim()) {
      await fetch(API.MEMORY(id), {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: updated.trim() }),
      });
      await loadMemoriesScreen();
      showToast('Memory updated.', 'success');
    }
  }
});

// ── PROJECTS & SCHEDULED WORKFLOWS SCREEN ─────────────────────────────────
async function loadProjectsAndWorkflows() {
  try {
    const [memRes, wfRes] = await Promise.all([fetch(API.MEMORIES), fetch(API.WORKFLOWS)]);
    const memories = memRes.ok ? await memRes.json() : [];
    const wfData = wfRes.ok ? await wfRes.json() : { workflows: [] };

    const projects = memories.filter((m) => m.category === 'project' || m.category === 'goal');
    const pBadge = document.getElementById('projects-count-badge');
    if (pBadge) pBadge.textContent = `${projects.filter((p) => p.active).length} active`;

    const pList = document.getElementById('projects-list');
    if (pList) {
      pList.innerHTML = projects.length === 0
        ? '<div style="color:var(--muted-2);font-size:13px;">No active projects or goals yet.</div>'
        : projects.map((p) => `
          <div class="item-tile">
            <div class="item-tile-top">
              <span class="badge-pill ${p.active ? 'mint' : 'muted'}">${escapeHtml(p.category)} · ${p.active ? 'In Progress' : 'Completed / Paused'}</span>
              <div class="form-row">
                <button type="button" class="os-btn" style="padding:4px 9px;font-size:11px;" data-proj-toggle="${escapeHtml(p.id)}">${p.active ? 'Mark Done' : 'Reopen'}</button>
                <button type="button" class="os-btn os-btn-danger" style="padding:4px 9px;font-size:11px;" data-proj-del="${escapeHtml(p.id)}">Remove</button>
              </div>
            </div>
            <div style="font-size:13.5px;color:var(--ink);">${escapeHtml(p.content)}</div>
          </div>
        `).join('');
    }

    const workflows = wfData.workflows || [];
    const wfList = document.getElementById('workflows-list');
    if (wfList) {
      wfList.innerHTML = workflows.length === 0
        ? '<div style="color:var(--muted-2);font-size:13px;">No scheduled workflows yet. Click "Seed Defaults".</div>'
        : workflows.map((wf) => {
          const enabled = Boolean(wf.enabled);
          const sched = wf.cron_hour !== null && wf.cron_hour !== undefined
            ? `${String(wf.cron_hour).padStart(2, '0')}:${String(wf.cron_minute || 0).padStart(2, '0')} UTC`
            : 'Manual';
          return `
            <div class="item-tile">
              <div class="item-tile-top">
                <div>
                  <div style="font-size:13.5px;font-weight:700;color:var(--ink);">${escapeHtml(wf.name)}</div>
                  <div style="font-size:11.5px;color:var(--muted-2);">${escapeHtml(wf.workflow_type)} · ${sched}</div>
                </div>
                <span class="badge-pill ${enabled ? 'mint' : 'muted'}">${enabled ? 'Active' : 'Paused'}</span>
              </div>
              <div class="form-row">
                <button type="button" class="os-btn" style="padding:4px 9px;font-size:11px;" data-wf-run="${escapeHtml(wf.id)}">Run Now</button>
                <button type="button" class="os-btn" style="padding:4px 9px;font-size:11px;" data-wf-toggle="${escapeHtml(wf.id)}" data-wf-next="${enabled ? '0' : '1'}">${enabled ? 'Pause' : 'Resume'}</button>
                <button type="button" class="os-btn os-btn-danger" style="padding:4px 9px;font-size:11px;" data-wf-del="${escapeHtml(wf.id)}">Delete</button>
              </div>
            </div>
          `;
        }).join('');
    }
  } catch {
    showToast('Error loading projects & workflows.', 'error');
  }
}

document.getElementById('add-project-form')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const inp = document.getElementById('new-project-input');
  const cat = document.getElementById('new-project-cat').value;
  if (!inp.value.trim()) return;
  await fetch(API.MEMORIES, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ category: cat, content: inp.value.trim() }),
  });
  inp.value = '';
  showToast('Added to projects & goals.', 'success');
  await loadProjectsAndWorkflows();
});

document.getElementById('projects-list')?.addEventListener('click', async (e) => {
  const tBtn = e.target.closest('[data-proj-toggle]');
  if (tBtn) {
    await fetch(API.MEMORY_TOGGLE(tBtn.dataset.projToggle), { method: 'POST' });
    await loadProjectsAndWorkflows();
    return;
  }
  const dBtn = e.target.closest('[data-proj-del]');
  if (dBtn) {
    await fetch(API.MEMORY(dBtn.dataset.projDel), { method: 'DELETE' });
    await loadProjectsAndWorkflows();
  }
});

document.getElementById('workflows-list')?.addEventListener('click', async (e) => {
  const runBtn = e.target.closest('[data-wf-run]');
  if (runBtn) {
    const box = document.getElementById('wf-output-box');
    if (box) box.textContent = 'Running workflow…';
    const res = await fetch(API.WORKFLOW_RUN(runBtn.dataset.wfRun), { method: 'POST' });
    const data = await res.json();
    if (box) box.textContent = data.result || data.detail || JSON.stringify(data, null, 2);
    showToast('Workflow executed.', 'success');
    await loadProjectsAndWorkflows();
    return;
  }
  const togBtn = e.target.closest('[data-wf-toggle]');
  if (togBtn) {
    const enable = togBtn.dataset.wfNext === '1';
    await fetch(enable ? API.WORKFLOW_RESUME(togBtn.dataset.wfToggle) : API.WORKFLOW_PAUSE(togBtn.dataset.wfToggle), { method: 'POST' });
    await loadProjectsAndWorkflows();
    return;
  }
  const delBtn = e.target.closest('[data-wf-del]');
  if (delBtn) {
    await fetch(API.WORKFLOW(delBtn.dataset.wfDel), { method: 'DELETE' });
    await loadProjectsAndWorkflows();
    showToast('Workflow deleted.', '');
  }
});

document.getElementById('create-workflow-form')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const name = document.getElementById('wf-name').value.trim();
  const wfType = document.getElementById('wf-type').value;
  const hr = document.getElementById('wf-hour').value;
  if (!name) return;
  await fetch(API.WORKFLOWS, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name,
      workflow_type: wfType,
      cron_hour: hr === '' ? null : parseInt(hr, 10),
    }),
  });
  document.getElementById('wf-name').value = '';
  showToast('Workflow scheduled.', 'success');
  await loadProjectsAndWorkflows();
});

document.getElementById('btn-refresh-workflows')?.addEventListener('click', loadProjectsAndWorkflows);
document.getElementById('btn-seed-workflows')?.addEventListener('click', async () => {
  await fetch(API.WORKFLOW_SEED, { method: 'POST' });
  showToast('Seeded default workflows.', 'success');
  await loadProjectsAndWorkflows();
});

document.getElementById('btn-run-morning')?.addEventListener('click', async () => {
  const box = document.getElementById('wf-output-box');
  if (box) box.textContent = 'Building prioritized morning plan…';
  const res = await fetch(API.MORNING_PLAN, { method: 'POST' });
  const data = await res.json();
  if (box) box.textContent = data.markdown || JSON.stringify(data, null, 2);
});

document.getElementById('btn-run-perf')?.addEventListener('click', async () => {
  const box = document.getElementById('wf-output-box');
  if (box) box.textContent = 'Analyzing weekly records…';
  const res = await fetch(API.PERF_ANALYSIS);
  const data = await res.json();
  if (box) box.textContent = data.markdown || JSON.stringify(data, null, 2);
});

document.getElementById('evening-review-form')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const tasks = document.getElementById('er-tasks').value.split(',').map((s) => s.trim()).filter(Boolean);
  const mood = document.getElementById('er-mood').value;
  const score = parseInt(document.getElementById('er-score').value || '8', 10);
  const notes = document.getElementById('er-notes').value.trim();
  const res = await fetch(API.EVENING_REVIEW, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tasks_done: tasks, mood, score, notes }),
  });
  const data = await res.json();
  const box = document.getElementById('wf-output-box');
  if (box) box.textContent = data.markdown || JSON.stringify(data, null, 2);
  showToast('Evening review logged.', 'success');
});

// ── TOOLS & INTEGRATIONS SCREEN ───────────────────────────────────────────
async function loadToolsScreen() {
  await Promise.all([loadRegisteredTools(), loadSubnetDevices(), loadSyncDevices()]);
}

async function loadRegisteredTools() {
  const list = document.getElementById('tools-registry-list');
  if (!list) return;
  try {
    const res = await fetch(API.TOOLS);
    const data = await res.json();
    const tools = data.tools || [];
    list.innerHTML = tools.length === 0
      ? '<div style="color:var(--muted-2);font-size:13px;">No tools registered.</div>'
      : tools.map((t) => `
        <div class="item-tile">
          <div class="item-tile-top">
            <span style="font-size:13.5px;font-weight:700;color:var(--ink);">${escapeHtml(t.name)}</span>
            <span class="badge-pill">${escapeHtml(t.risk_level || 'sandboxed')}</span>
          </div>
          <div style="font-size:12.5px;color:var(--muted);">${escapeHtml(t.description || '')}</div>
        </div>
      `).join('');
  } catch {
    list.innerHTML = '<div style="color:var(--danger);font-size:12.5px;">Failed to load tools.</div>';
  }
}

async function loadSubnetDevices() {
  const list = document.getElementById('tools-devices-list');
  if (!list) return;
  list.innerHTML = '<div style="color:var(--muted-2);font-size:13px;">Scanning subnet…</div>';
  try {
    const res = await fetch(API.DEVICES);
    const data = await res.json();
    const devs = data.devices || [];
    list.innerHTML = devs.length === 0
      ? '<div style="color:var(--muted-2);font-size:13px;">No devices detected.</div>'
      : devs.map((d) => `
        <div class="item-tile">
          <div class="item-tile-top">
            <span style="font-size:13.5px;font-weight:700;">${escapeHtml(d.hostname || 'Device')}</span>
            <span class="badge-pill mint">${escapeHtml(d.status || 'online')}</span>
          </div>
          <div style="font-size:12px;color:var(--muted);font-family:var(--mono);">IP: ${escapeHtml(d.ip)} · MAC: ${escapeHtml(d.mac || 'N/A')}</div>
        </div>
      `).join('');
  } catch {
    list.innerHTML = '<div style="color:var(--danger);font-size:12.5px;">Device scan unavailable.</div>';
  }
}

async function loadSyncDevices() {
  const pill = document.getElementById('sync-status-pill');
  const list = document.getElementById('sync-devices-list');
  if (!pill || !list) return;
  try {
    const [stRes, devsRes] = await Promise.all([fetch(API.SYNC_STATUS), fetch(API.SYNC_DEVICES)]);
    const st = await stRes.json();
    const devs = (await devsRes.json()).devices || [];
    pill.textContent = `Host: ${st.bound_host} · ${st.active_devices} active`;
    list.innerHTML = devs.length === 0
      ? '<div style="color:var(--muted-2);font-size:12.5px;">No devices paired yet.</div>'
      : devs.map((d) => `
        <div class="item-tile">
          <div class="item-tile-top">
            <div>
              <div style="font-size:13px;font-weight:600;">${escapeHtml(d.device_name)}</div>
              <div style="font-size:11px;color:var(--muted-2);">Permissions: ${escapeHtml(d.permissions)}</div>
            </div>
            <div class="form-row">
              <span class="badge-pill ${d.revoked ? 'muted' : 'mint'}">${d.revoked ? 'Revoked' : 'Active'}</span>
              ${d.revoked ? '' : `<button type="button" class="os-btn os-btn-danger" style="padding:4px 9px;font-size:11px;" data-revoke-dev="${escapeHtml(d.id)}">Revoke</button>`}
            </div>
          </div>
        </div>
      `).join('');
  } catch {
    pill.textContent = 'Unavailable';
  }
}

document.getElementById('refresh-tools-btn')?.addEventListener('click', loadRegisteredTools);
document.getElementById('scan-devices-btn')?.addEventListener('click', loadSubnetDevices);

document.querySelectorAll('[data-open-app]').forEach((btn) => {
  btn.addEventListener('click', async () => {
    const appName = btn.dataset.openApp;
    const res = await fetch(API.OPEN_APP, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ app: appName }),
    });
    const data = await res.json();
    showToast(res.ok ? (data.result || `Launched ${appName}`) : (data.detail || 'Launch blocked'), res.ok ? 'success' : 'error');
  });
});

document.getElementById('btn-voice-codeword')?.addEventListener('click', async () => {
  const res = await fetch(API.VOICE_MODE, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ codeword: 'aslamlyekum', simulate: true }),
  });
  const data = await res.json();
  showToast(data.message || 'Voice wake triggered.', 'success');
});

document.getElementById('btn-pair-device')?.addEventListener('click', async () => {
  const inp = document.getElementById('sync-device-name');
  const perms = document.getElementById('sync-device-perms').value;
  if (!inp.value.trim()) return showToast('Enter a device name.', 'error');
  const res = await fetch(API.SYNC_REGISTER, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ device_name: inp.value.trim(), permissions: perms }),
  });
  const data = await res.json();
  if (data.token) {
    const banner = document.getElementById('sync-token-banner');
    if (banner) {
      banner.style.display = 'block';
      banner.textContent = `Device: ${data.device_name} (${data.permissions})\nOne-Time Sync Token (save securely):\n${data.token}`;
    }
    inp.value = '';
    showToast('Device token generated.', 'success');
    await loadSyncDevices();
  }
});

document.getElementById('sync-devices-list')?.addEventListener('click', async (e) => {
  const btn = e.target.closest('[data-revoke-dev]');
  if (!btn) return;
  await fetch(API.SYNC_REVOKE(btn.dataset.revokeDev), { method: 'POST' });
  showToast('Device token revoked.', '');
  await loadSyncDevices();
});

// ── SETTINGS SCREEN ───────────────────────────────────────────────────────
async function loadSettingsScreen() {
  try {
    const [cfgRes, voiceRes, profRes] = await Promise.all([
      fetch(API.CONFIG),
      fetch(API.VOICE_CONFIG),
      fetch(API.PROFILE),
    ]);

    if (cfgRes.ok) {
      const cfg = await cfgRes.json();
      const badge = document.getElementById('settings-api-badge');
      if (badge) {
        badge.className = `badge-pill ${cfg.is_configured ? 'mint' : 'warn'}`;
        badge.textContent = cfg.is_configured ? `Connected (${cfg.provider})` : 'Not Configured';
      }
      const sel = document.getElementById('settings-model-select');
      if (sel && Array.isArray(cfg.available_models)) {
        const models = [...cfg.available_models];
        if (cfg.model && !models.some((m) => m.id === cfg.model)) {
          models.unshift({ id: cfg.model, name: `${cfg.model} (Current)`, provider: cfg.provider || 'claude' });
        }
        sel.innerHTML = models.map((m) =>
          `<option value="${escapeHtml(m.id)}" data-provider="${escapeHtml(m.provider)}" ${m.id === cfg.model ? 'selected' : ''}>${escapeHtml(m.name)}</option>`
        ).join('');
      }
    }

    if (voiceRes.ok) {
      const vc = await voiceRes.json();
      state.ttsEnabled = Boolean(vc.tts_enabled && !vc.muted);
      state.voiceRate = vc.rate || 175;
      updateTtsUi();
      const rateEl = document.getElementById('pref-voice-rate');
      if (rateEl) rateEl.value = String(state.voiceRate);
    }

    if (profRes.ok) {
      const pData = await profRes.json();
      if (pData.profile) {
        document.getElementById('prof-name').value = pData.profile.name || '';
        document.getElementById('prof-role').value = pData.profile.role || '';
        document.getElementById('prof-interests').value = pData.profile.interests || '';
      }
    }
  } catch {
    showToast('Could not load all settings.', 'error');
  }
}

document.getElementById('ai-config-form')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const sel = document.getElementById('settings-model-select');
  const keyInput = document.getElementById('settings-api-key-input');
  const opt = sel.options[sel.selectedIndex];
  const provider = opt?.dataset?.provider || 'claude';
  const payload = { provider, model: sel.value };
  if (keyInput.value.trim()) payload.api_key = keyInput.value.trim();

  const res = await fetch(API.CONFIG, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  keyInput.value = '';
  showToast(data.success ? `Active model set to ${data.model}` : (data.message || 'Verification failed'), data.success ? 'success' : 'error');
  await checkStatus();
  await loadSettingsScreen();
});

document.getElementById('pref-particles')?.addEventListener('change', (e) => {
  visuals.setParticlesEnabled(e.target.checked);
  try { localStorage.setItem('ben_particles', e.target.checked ? '1' : '0'); } catch {}
});

document.getElementById('pref-orb-theme')?.addEventListener('change', (e) => {
  visuals.setOrbTheme(e.target.value);
  try { localStorage.setItem('ben_orb_theme', e.target.value); } catch {}
});

document.getElementById('pref-auto-tts')?.addEventListener('change', (e) => {
  state.autoSpeak = e.target.checked;
});

document.getElementById('pref-voice-rate')?.addEventListener('change', async (e) => {
  state.voiceRate = Number(e.target.value);
  await fetch(API.VOICE_CONFIG, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ rate: state.voiceRate }),
  });
});

document.getElementById('profile-form')?.addEventListener('submit', async (e) => {
  e.preventDefault();
  const name = document.getElementById('prof-name').value.trim();
  const role = document.getElementById('prof-role').value.trim() || 'boss';
  const interests = document.getElementById('prof-interests').value.trim();
  if (!name || !interests) return;
  const res = await fetch(API.PROFILE, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, role, interests }),
  });
  showToast(res.ok ? 'Personal profile saved.' : 'Could not save profile.', res.ok ? 'success' : 'error');
});

// ── SYSTEM STATUS SCREEN (LIVE BACKEND DATA ONLY) ─────────────────────────
async function probeEndpoint(url) {
  const t0 = performance.now();
  try {
    const res = await fetch(url);
    const ms = Math.round(performance.now() - t0);
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, ms, data };
  } catch (err) {
    return { ok: false, status: 0, ms: Math.round(performance.now() - t0), data: { error: err.message } };
  }
}

async function runTelemetryProbe() {
  const [st, cfg, ext, voice, sync] = await Promise.all([
    probeEndpoint(API.STATUS),
    probeEndpoint(API.CONFIG),
    probeEndpoint(API.EXT_STATUS),
    probeEndpoint(API.VOICE_CONFIG),
    probeEndpoint(API.SYNC_STATUS),
  ]);

  document.getElementById('tel-backend-state').textContent = st.ok ? 'Connected' : 'Offline';
  document.getElementById('tel-backend-latency').textContent = `Measured /api/chat/status: ${st.ms} ms`;

  document.getElementById('tel-ai-state').textContent = cfg.ok ? String(cfg.data.provider || 'AI').toUpperCase() : 'Unavailable';
  document.getElementById('tel-ai-model').textContent = cfg.ok
    ? `${cfg.data.model} · ${cfg.data.is_configured ? 'Key Configured' : 'Key Missing'}`
    : 'Config probe failed';

  document.getElementById('tel-session-turns').textContent = st.ok ? `${st.data.message_count ?? 0} turns` : '—';
  document.getElementById('tel-session-id').textContent = st.ok ? `Session: ${st.data.session_id}` : 'No session';

  const subsystems = [
    { name: 'Chat & Streaming Engine', ok: st.ok, detail: `HTTP ${st.status} · ${st.ms} ms` },
    { name: 'AI Client Credentials', ok: cfg.ok && cfg.data.is_configured, detail: cfg.data.is_configured ? `${cfg.data.key_char_count} chars (redacted)` : 'No active API key configured' },
    { name: 'Chrome Extension Bridge', ok: ext.ok, detail: ext.ok ? `v${ext.data.version} · ${ext.ms} ms` : 'Unavailable' },
    { name: 'Voice Engine (STT / TTS)', ok: voice.ok, detail: voice.ok ? `Muted: ${voice.data.muted} · Rate: ${voice.data.rate}` : 'Unavailable' },
    { name: 'Cross-Device Sync Layer', ok: sync.ok, detail: sync.ok ? `${sync.data.bound_host} · ${sync.data.active_devices} paired` : 'Unavailable' },
  ];

  document.getElementById('tel-subsystems-list').innerHTML = subsystems.map((s) => `
    <div class="item-tile">
      <div class="item-tile-top">
        <span style="font-size:13.5px;font-weight:600;">${escapeHtml(s.name)}</span>
        <span class="badge-pill ${s.ok ? 'mint' : 'warn'}">${s.ok ? 'Operational' : 'Attention'}</span>
      </div>
      <div style="font-size:12px;color:var(--muted);">${escapeHtml(s.detail)}</div>
    </div>
  `).join('');

  document.getElementById('tel-diagnostic-log').textContent = JSON.stringify({
    timestamp: new Date().toISOString(),
    chat_status: st.data,
    extension_status: ext.data,
    sync_status: sync.data,
  }, null, 2);
}

document.getElementById('refresh-telemetry-btn')?.addEventListener('click', runTelemetryProbe);

// ── Restore Saved Visual Preferences & Boot App ───────────────────────────
(async function init() {
  try {
    if (localStorage.getItem('ben_particles') === '0') {
      visuals.setParticlesEnabled(false);
      const cb = document.getElementById('pref-particles');
      if (cb) cb.checked = false;
    }
    const savedTheme = localStorage.getItem('ben_orb_theme');
    if (savedTheme) {
      visuals.setOrbTheme(savedTheme);
      const sel = document.getElementById('pref-orb-theme');
      if (sel) sel.value = savedTheme;
    }
  } catch {}

  await checkStatus();

  try {
    const [histRes, voiceRes] = await Promise.all([fetch(API.HISTORY), fetch(API.VOICE_CONFIG)]);
    if (voiceRes.ok) {
      const vc = await voiceRes.json();
      state.ttsEnabled = Boolean(vc.tts_enabled && !vc.muted);
      state.voiceRate = vc.rate || 175;
      updateTtsUi();
    }
    if (histRes.ok) {
      const h = await histRes.json();
      state.sessionId = h.session_id || state.sessionId;
      if (h.messages && h.messages.length > 0) {
        renderLoadedMessages(h.messages);
      }
    }
  } catch {}

  await refreshSidebarHistory();
  setInterval(checkStatus, 30000);
  textarea.focus();
})();
