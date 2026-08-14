const appRoot = document.querySelector('#app');
const portal = document.querySelector('#portal');

const APP = {
  token: localStorage.getItem('nextStepToken') || sessionStorage.getItem('nextStepToken') || '',
  remember: Boolean(localStorage.getItem('nextStepToken')),
  session: null,
  bootstrap: null,
  activeChildId: localStorage.getItem('nextStepActiveChild') || '',
  route: '',
  ws: null,
  wsReconnectTimer: null,
  connection: 'offline',
  refreshTimer: null,
  authTab: 'parent',
  showAllToday: false,
  currentChatConversationId: null,
  chatLastMessageId: '',
  realtimeConnectedOnce: false,
  pendingDeepLink: null,
  childTodayDate: '',
  childTodayStatus: 'ALL',
  childMapSkillKey: '',
  childStoreTab: 'rewards',
  childStoreFilter: 'all',
  childRulesTab: 'child',
  childPathDays: 30,
  childPathFrom: '',
  childPathTo: '',
  globalHandlersBound: false,
};

const STATUS_LABELS = {
  OPEN: 'Открыто', SUBMITTED: 'Ждёт подтверждения', APPROVED: 'Подтверждено', RETURNED: 'Возвращено',
  DECLINED: 'Сейчас не получается', SKIPPED: 'Пропущено', CANCELLED: 'Отменено', ACTIVE: 'Активно',
  PAUSED: 'Приостановлено', ARCHIVED: 'Архив', PENDING: 'Ожидает решения', APPLIED: 'Применено',
  REVERSED: 'Отменено', REJECTED: 'Отклонено', WITHDRAWN: 'Отозвано', REQUESTED: 'Ожидает выдачи',
  FULFILLED: 'Выдано', COMMON: 'Обычный', RARE: 'Редкий', EPIC: 'Эпический', LEGENDARY: 'Легендарный',
  PASSWORD_PENDING: 'Ожидает установки пароля', SENT: 'Отправлено', DELIVERED: 'Доставлено', READ: 'Прочитано',
};
const SKILL_ICONS = { food: '🌱', study: '🏫', courage: '🛡️', routine: '🧭', social: '⚓', calm: '🍃' };
const SLOT_LABELS = { HEAD: 'Голова', BACK: 'Спина', HAND: 'Рука', AURA: 'Аура', COMPANION: 'Спутник', BACKGROUND: 'Фон' };
const NAV = {
  PARENT: [
    ['plan', '📅', 'План'], ['skills', '🌱', 'Скиллы'], ['rules', '📜', 'Правила'], ['rewards', '💎', 'Награды'],
    ['chat', '💬', 'Чат'], ['progress', '📊', 'Прогресс'], ['more', '⚙️', 'Ещё'],
  ],
  CHILD: [
    ['today', '🏠', 'Сегодня'], ['map', '🗺️', 'Карта'], ['character', '🦊', 'Персонаж'], ['store', '💎', 'Магазин'],
    ['rules', '📖', 'Правила'], ['chat', '💬', 'Чат'], ['path', '✨', 'Мой путь'],
  ],
};

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;').replaceAll("'", '&#039;');
}
function attr(value) { return escapeHtml(value).replaceAll('`', '&#096;'); }
function clamp(value, min, max) { return Math.max(min, Math.min(max, value)); }
function uuid() { return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`; }
function todayIso() { return new Date().toISOString().slice(0, 10); }
function localDateTimeInput(date = new Date()) {
  const shifted = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return shifted.toISOString().slice(0, 16);
}
function formatDate(value, withTime = false) {
  if (!value) return '—';
  const date = new Date(value.length === 10 ? `${value}T12:00:00` : value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('ru-RU', withTime ? { dateStyle: 'medium', timeStyle: 'short' } : { dateStyle: 'medium' }).format(date);
}
function statusChip(status) {
  return `<span class="status" data-status="${attr(status)}">${escapeHtml(STATUS_LABELS[status] || status)}</span>`;
}
function rewardPills(xp, stars) {
  return `<span class="reward">✨ +${Number(xp || 0)} XP</span><span class="reward star">⭐ +${Number(stars || 0)}</span>`;
}
function progressBar(percent, label = '') {
  return `<div class="progress" role="progressbar" aria-label="${attr(label || 'Прогресс')}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${clamp(Number(percent || 0), 0, 100)}"><span style="width:${clamp(Number(percent || 0), 0, 100)}%"></span></div>`;
}
function skeleton(count = 3) { return `<div class="grid grid-${Math.min(count, 3)}" aria-busy="true">${Array.from({ length: count }, () => '<div class="skeleton"></div>').join('')}</div>`; }
function emptyState(icon, title, text, actionHtml = '') {
  return `<div class="empty"><div class="empty-icon">${icon}</div><h3>${escapeHtml(title)}</h3><p>${escapeHtml(text)}</p>${actionHtml}</div>`;
}
function filePreview(file) {
  if (!file) return '';
  const contentUrl = file.contentUrl || file.originalUrl || '';
  if (file.mime?.startsWith('image/')) {
    const thumbnailUrl = file.thumbnailUrl || contentUrl;
    return `<button class="file-preview-button" type="button" data-secure-file-url="${attr(contentUrl)}" data-secure-file-name="${attr(file.originalName || 'image')}" data-secure-open="true" aria-label="Открыть ${attr(file.originalName || 'изображение')}"><img data-protected-src="${attr(thumbnailUrl)}" data-fallback-src="/assets/image-placeholder.svg" src="/assets/image-placeholder.svg" alt="${attr(file.originalName)}" class="preview-image"></button>`;
  }
  return `<button class="btn btn-small btn-ghost" type="button" data-secure-file-url="${attr(contentUrl)}" data-secure-file-name="${attr(file.originalName || 'file')}" data-secure-open="true">📎 ${escapeHtml(file.originalName)}</button>`;
}

class ApiError extends Error {
  constructor(payload, status) {
    super(payload?.message || `Ошибка ${status}`);
    this.status = status;
    this.code = payload?.code;
    this.fieldErrors = payload?.fieldErrors || {};
    this.payload = payload;
  }
}

async function api(path, options = {}) {
  const method = options.method || 'GET';
  const headers = new Headers(options.headers || {});
  if (APP.token) headers.set('Authorization', `Bearer ${APP.token}`);
  if (options.idempotent) headers.set('Idempotency-Key', options.idempotencyKey || uuid());
  let body = options.body;
  if (body !== undefined && !(body instanceof FormData) && typeof body !== 'string') {
    headers.set('Content-Type', 'application/json');
    body = JSON.stringify(body);
  }
  const response = await fetch(`/api${path}`, { method, headers, body, credentials: 'include' });
  if (response.status === 204) return null;
  const contentType = response.headers.get('content-type') || '';
  const payload = contentType.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) {
    if (response.status === 401 && APP.token) {
      clearSession(false);
      renderAuth('parent', 'Сессия завершилась. Войдите снова.');
    }
    throw new ApiError(payload, response.status);
  }
  return payload;
}

async function apiItems(path, options = {}) {
  const separator = path.includes('?') ? '&' : '?';
  let nextPath = `${path}${separator}limit=${options.limit || 100}`;
  const items = [];
  for (let pageNumber = 0; pageNumber < (options.maxPages || 50); pageNumber += 1) {
    const page = await api(nextPath);
    if (Array.isArray(page)) return [...items, ...page];
    items.push(...(page.items || []));
    if (!page.nextCursor) return items;
    nextPath = `${path}${separator}limit=${options.limit || 100}&cursor=${encodeURIComponent(page.nextCursor)}`;
  }
  throw new ApiError({ message: 'Список слишком велик для безопасной загрузки.' }, 422);
}

function setToken(token, remember = true) {
  APP.token = token || '';
  APP.remember = remember;
  localStorage.removeItem('nextStepToken');
  sessionStorage.removeItem('nextStepToken');
  if (token) (remember ? localStorage : sessionStorage).setItem('nextStepToken', token);
}
function clearSession(navigateToAuth = true) {
  setToken('', false);
  APP.session = null;
  APP.bootstrap = null;
  APP.activeChildId = '';
  localStorage.removeItem('nextStepActiveChild');
  if (APP.ws) { try { APP.ws.close(); } catch {} }
  clearTimeout(APP.wsReconnectTimer);
  APP.wsReconnectTimer = null;
  APP.ws = null;
  APP.realtimeConnectedOnce = false;
  APP.currentChatConversationId = null;
  APP.chatLastMessageId = '';
  APP.connection = 'offline';
  if (navigateToAuth) renderAuth('parent');
}
function activeChild() {
  if (!APP.bootstrap) return null;
  if (APP.session?.role === 'CHILD') return APP.bootstrap.child;
  return APP.bootstrap.children?.find(child => child.id === APP.activeChildId) || APP.bootstrap.child;
}
function routeForDefault(role) { return role === 'PARENT' ? 'plan' : 'today'; }
function navigate(route, replace = false) {
  const hash = `#/${APP.session?.role === 'PARENT' ? 'parent' : 'child'}/${route}`;
  if (replace) {
    history.replaceState(null, '', hash);
    void handleRoute();
  } else if (location.hash === hash) {
    void handleRoute();
  } else {
    location.hash = hash;
  }
}
function parseRoute() {
  const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  const expectedRole = APP.session?.role === 'PARENT' ? 'parent' : 'child';
  if (parts[0] !== expectedRole || !parts[1]) return routeForDefault(APP.session?.role);
  return parts[1];
}

function toast(message, type = 'success', timeout = 3500) {
  let stack = document.querySelector('.toast-stack');
  if (!stack) {
    stack = document.createElement('div');
    stack.className = 'toast-stack';
    portal.appendChild(stack);
  }
  const item = document.createElement('div');
  item.className = `toast ${type}`;
  item.setAttribute('role', type === 'error' ? 'alert' : 'status');
  item.textContent = message;
  stack.appendChild(item);
  setTimeout(() => item.remove(), timeout);
}
function showFormErrors(form, error) {
  form.querySelectorAll('[aria-invalid="true"]').forEach(el => el.removeAttribute('aria-invalid'));
  form.querySelectorAll('.field-error').forEach(el => el.remove());
  const fields = error?.fieldErrors || {};
  let first = null;
  for (const [name, message] of Object.entries(fields)) {
    const input = form.querySelector(`[name="${CSS.escape(name)}"]`) || form.querySelector(`[name="${CSS.escape(name.split('.')[0])}"]`);
    if (!input) continue;
    input.setAttribute('aria-invalid', 'true');
    const errorEl = document.createElement('div');
    errorEl.className = 'field-error';
    errorEl.textContent = message;
    input.closest('.field')?.appendChild(errorEl);
    first ||= input;
  }
  (first || form.querySelector('input,select,textarea,button'))?.focus();
  if (!Object.keys(fields).length && error?.message) toast(error.message, 'error');
}

function openDialog({ title, body, wide = false, footer = '', onOpen = null, onClose = null, closeOnBackdrop = true }) {
  const wrapper = document.createElement('div');
  wrapper.className = 'dialog-backdrop';
  wrapper.innerHTML = `
    <section class="dialog ${wide ? 'wide' : ''}" role="dialog" aria-modal="true" aria-labelledby="dialog-title">
      <header class="dialog-head"><h2 id="dialog-title">${escapeHtml(title)}</h2><button class="close-button" type="button" data-dialog-close aria-label="Закрыть">✕</button></header>
      <div class="dialog-body">${body}</div>
      ${footer ? `<footer class="dialog-foot">${footer}</footer>` : ''}
    </section>`;
  portal.appendChild(wrapper);
  queueMicrotask(() => { void hydrateProtectedImages(wrapper); });
  const dialog = wrapper.querySelector('.dialog');
  let closed = false;
  const escapeHandler = event => { if (event.key === 'Escape') close(); };
  const close = () => {
    if (closed) return;
    closed = true;
    document.removeEventListener('keydown', escapeHandler);
    try { onClose?.(); } catch (error) { console.error(error); }
    wrapper.remove();
  };
  wrapper.querySelector('[data-dialog-close]').addEventListener('click', close);
  if (closeOnBackdrop) wrapper.addEventListener('mousedown', event => { if (event.target === wrapper) close(); });
  document.addEventListener('keydown', escapeHandler);
  const focusable = dialog.querySelector('input,select,textarea,button,a[href]');
  setTimeout(() => focusable?.focus(), 0);
  if (onOpen) onOpen(wrapper, close);
  return { wrapper, dialog, close };
}

function confirmDialog(title, text, confirmLabel = 'Подтвердить', danger = false) {
  return new Promise(resolve => {
    openDialog({
      title,
      body: `<p>${escapeHtml(text)}</p>`,
      footer: `<button class="btn btn-ghost" data-no type="button">Отмена</button><button class="btn ${danger ? 'btn-danger' : 'btn-primary'}" data-yes type="button">${escapeHtml(confirmLabel)}</button>`,
      onOpen(wrapper, close) {
        wrapper.querySelector('[data-no]').addEventListener('click', () => { close(); resolve(false); });
        wrapper.querySelector('[data-yes]').addEventListener('click', () => { close(); resolve(true); });
      },
    });
  });
}

function formValues(form) {
  const result = {};
  for (const element of form.elements) {
    if (!element.name || element.disabled) continue;
    if (element.type === 'checkbox') result[element.name] = element.checked;
    else if (element.type === 'radio') { if (element.checked) result[element.name] = element.value; }
    else if (element.multiple) result[element.name] = Array.from(element.selectedOptions).map(o => o.value);
    else result[element.name] = element.value;
  }
  return result;
}

function uploadFile(file, purpose, progressEl = null) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/files');
    if (APP.token) xhr.setRequestHeader('Authorization', `Bearer ${APP.token}`);
    xhr.upload.addEventListener('progress', event => {
      if (event.lengthComputable && progressEl) progressEl.style.width = `${Math.round(event.loaded / event.total * 100)}%`;
    });
    xhr.addEventListener('load', () => {
      let payload = {};
      try { payload = JSON.parse(xhr.responseText || '{}'); } catch {}
      if (xhr.status >= 200 && xhr.status < 300) resolve(payload);
      else reject(new ApiError(payload, xhr.status));
    });
    xhr.addEventListener('error', () => reject(new ApiError({ message: 'Не удалось загрузить файл.' }, 0)));
    const data = new FormData();
    data.append('purpose', purpose);
    data.append('file', file);
    data.append('clientId', uuid());
    xhr.send(data);
  });
}

async function loadSession() {
  APP.session = await api('/auth/session');
  APP.activeChildId = APP.session.role === 'CHILD' ? APP.session.child.id : (
    APP.activeChildId && APP.session.children.some(child => child.id === APP.activeChildId)
      ? APP.activeChildId : APP.session.children.find(child => child.status === 'ACTIVE')?.id
  );
  if (APP.activeChildId) localStorage.setItem('nextStepActiveChild', APP.activeChildId);
  await loadBootstrap();
  connectRealtime();
}
async function loadBootstrap() {
  const query = APP.session.role === 'PARENT' && APP.activeChildId ? `?activeChildId=${encodeURIComponent(APP.activeChildId)}` : '';
  APP.bootstrap = await api(`/bootstrap${query}`);
  if (APP.session.role === 'PARENT') {
    APP.activeChildId = APP.bootstrap.child?.id || '';
    if (APP.activeChildId) localStorage.setItem('nextStepActiveChild', APP.activeChildId);
    else localStorage.removeItem('nextStepActiveChild');
  }
}
function scheduleRefresh() {
  clearTimeout(APP.refreshTimer);
  APP.refreshTimer = setTimeout(async () => {
    try { await loadBootstrap(); await renderCurrentScreen(); updateTopbar(); } catch (error) { console.error(error); }
  }, 250);
}
function connectRealtime() {
  if (!APP.token) return;
  clearTimeout(APP.wsReconnectTimer);
  APP.wsReconnectTimer = null;
  if (APP.ws) { try { APP.ws.close(); } catch {} }
  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  APP.connection = 'reconnecting';
  updateConnection();
  const ws = new WebSocket(`${protocol}//${location.host}/ws`);
  APP.ws = ws;
  ws.addEventListener('open', () => {
    APP.connection = 'connected'; updateConnection();
    if (APP.realtimeConnectedOnce) void syncChatAfterReconnect();
    APP.realtimeConnectedOnce = true;
  });
  ws.addEventListener('message', event => {
    if (event.data === 'pong') return;
    scheduleRefresh();
  });
  ws.addEventListener('close', () => {
    if (APP.ws !== ws) return;
    APP.connection = navigator.onLine ? 'reconnecting' : 'offline';
    updateConnection();
    if (APP.token) APP.wsReconnectTimer=setTimeout(connectRealtime, 2000);
  });
  ws.addEventListener('error', () => { if(APP.ws!==ws)return;APP.connection = 'offline'; updateConnection(); });
}
async function syncChatAfterReconnect() {
  if (!APP.currentChatConversationId || !APP.chatLastMessageId) return;
  try {
    const page = await api(`/conversations/${APP.currentChatConversationId}/messages?after=${encodeURIComponent(APP.chatLastMessageId)}&limit=100`);
    if (page.items?.length) scheduleRefresh();
  } catch (error) {
    console.warn('Не удалось проверить новые сообщения после reconnect', error);
    scheduleRefresh();
  }
}
function updateConnection() {
  const el = document.querySelector('.connection');
  if (!el) return;
  el.dataset.state = APP.connection;
  el.querySelector('span:last-child').textContent = APP.connection === 'connected' ? 'Онлайн' : APP.connection === 'reconnecting' ? 'Переподключение…' : 'Офлайн';
}

function authBrand() {
  return `<div class="brand"><span class="brand-mark">☾</span><span>Следующий шаг</span></div>`;
}

function renderAuth(tab = 'parent', notice = '') {
  APP.authTab = tab;
  const setupToken = new URLSearchParams(location.search).get('setupToken');
  if (setupToken) return renderPasswordSetup(setupToken);
  const tabButtons = `
    <div class="auth-tabs" role="tablist">
      <button type="button" data-auth-tab="parent" class="${tab === 'parent' ? 'active' : ''}">Взрослый</button>
      <button type="button" data-auth-tab="child" class="${tab === 'child' ? 'active' : ''}">Ребёнок</button>
      <button type="button" data-auth-tab="register" class="${tab === 'register' ? 'active' : ''}">Регистрация</button>
    </div>`;
  let form = '';
  if (tab === 'parent') {
    form = `<form class="form" id="parent-login-form">
      <div class="field"><label for="login-email">Email</label><input class="input" id="login-email" name="email" type="email" autocomplete="username" required value="demo@luna.local"></div>
      <div class="field"><label for="login-password">Пароль</label><input class="input" id="login-password" name="password" type="password" autocomplete="current-password" required value="Parent12345"></div>
      <label class="checkbox"><input type="checkbox" name="rememberDevice" checked><span>Запомнить устройство</span></label>
      <button class="btn btn-primary" type="submit">Войти как взрослый</button>
    </form>`;
  } else if (tab === 'child') {
    form = `<form class="form" id="child-login-form">
      <div class="field"><label for="child-login">Логин</label><input class="input" id="child-login" name="login" autocomplete="username" required value="murzala"></div>
      <div class="field"><label for="child-password">Пароль</label><input class="input" id="child-password" name="password" type="password" autocomplete="current-password" required value="Child12345"></div>
      <label class="checkbox"><input type="checkbox" name="rememberDevice" checked><span>Запомнить устройство</span></label>
      <button class="btn btn-primary" type="submit">Войти как ребёнок</button>
    </form>`;
  } else {
    const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Europe/Moscow';
    form = `<form class="form" id="register-form">
      <div class="form-grid"><div class="field"><label for="reg-parent">Имя взрослого</label><input class="input" id="reg-parent" name="parentName" required></div>
      <div class="field"><label for="reg-email">Email</label><input class="input" id="reg-email" name="email" type="email" required></div></div>
      <div class="form-grid"><div class="field"><label for="reg-pass">Пароль</label><input class="input" id="reg-pass" name="password" type="password" minlength="10" required></div>
      <div class="field"><label for="reg-pass2">Повтор пароля</label><input class="input" id="reg-pass2" name="passwordRepeat" type="password" minlength="10" required></div></div>
      <div class="field"><label for="reg-house">Название семьи</label><input class="input" id="reg-house" name="householdName" required></div>
      <div class="form-grid"><div class="field"><label for="reg-child">Имя ребёнка</label><input class="input" id="reg-child" name="childName" required></div>
      <div class="field"><label for="reg-login">Логин ребёнка</label><input class="input" id="reg-login" name="childLogin" pattern="[A-Za-z0-9._-]{3,32}" required></div></div>
      <div class="field"><label for="reg-tz">Часовой пояс</label><input class="input" id="reg-tz" name="timezone" value="${attr(browserTz)}" required></div>
      <label class="checkbox"><input type="checkbox" name="privacyAccepted" required><span>Согласен(на) с локальным хранением семейных данных</span></label>
      <button class="btn btn-primary" type="submit">Создать семейное пространство</button>
    </form>`;
  }
  appRoot.innerHTML = `<main class="auth-page"><section class="auth-card">
    <div class="auth-hero">${authBrand()}<img class="auth-character" src="/assets/murzala-front.png" alt="Персонаж Мурзала"><div class="auth-copy"><h1>Не весь путь.<br>Только следующий шаг ✨</h1><p>Маленькие понятные задания, развитие навыков, семейные правила и награды без сравнения детей.</p></div></div>
    <div class="auth-form-wrap">${authBrand()}<h2>${tab === 'register' ? 'Новая семья' : 'Вход'}</h2>${notice ? `<p class="status" data-status="RETURNED">${escapeHtml(notice)}</p>` : ''}${tabButtons}${form}
      <div class="demo-row"><strong>Демо уже заполнено</strong><br>Взрослый: demo@luna.local / Parent12345<br>Ребёнок: murzala / Child12345<div class="demo-actions"><button class="btn btn-small btn-ghost" data-demo="parent">Открыть взрослого</button><button class="btn btn-small btn-ghost" data-demo="child">Открыть ребёнка</button><button class="btn btn-small btn-ghost" data-reset-demo>Сбросить демо</button></div></div>
    </div></section></main>`;
  appRoot.querySelectorAll('[data-auth-tab]').forEach(button => button.addEventListener('click', () => renderAuth(button.dataset.authTab)));
  appRoot.querySelector('[data-demo="parent"]')?.addEventListener('click', () => submitLogin('parent', { email: 'demo@luna.local', password: 'Parent12345', rememberDevice: true }));
  appRoot.querySelector('[data-demo="child"]')?.addEventListener('click', () => submitLogin('child', { login: 'murzala', password: 'Child12345', rememberDevice: true }));
  appRoot.querySelector('[data-reset-demo]')?.addEventListener('click', async () => {
    try { await api('/dev/reset-demo', { method: 'POST' }); toast('Демо-данные восстановлены.'); renderAuth(tab); } catch (error) { toast(error.message, 'error'); }
  });
  appRoot.querySelector('#parent-login-form')?.addEventListener('submit', async event => {
    event.preventDefault(); const values = formValues(event.currentTarget); await submitLogin('parent', values, event.currentTarget);
  });
  appRoot.querySelector('#child-login-form')?.addEventListener('submit', async event => {
    event.preventDefault(); const values = formValues(event.currentTarget); await submitLogin('child', values, event.currentTarget);
  });
  appRoot.querySelector('#register-form')?.addEventListener('submit', async event => {
    event.preventDefault(); const formEl = event.currentTarget; const values = formValues(formEl);
    if (values.password !== values.passwordRepeat) return showFormErrors(formEl, { fieldErrors: { passwordRepeat: 'Пароли не совпадают' } });
    const submit = formEl.querySelector('[type="submit"]'); submit.disabled = true;
    try {
      const { passwordRepeat: _passwordRepeat, ...registerPayload } = values;
      const result = await api('/auth/register', { method: 'POST', body: registerPayload });
      setToken(result.token, true); await loadSession(); navigate('more', true); renderShell(); toast('Семейное пространство создано.');
    } catch (error) { showFormErrors(formEl, error); } finally { submit.disabled = false; }
  });
}

async function submitLogin(role, values, formEl = null) {
  const submit = formEl?.querySelector('[type="submit"]'); if (submit) submit.disabled = true;
  try {
    const result = await api(role === 'parent' ? '/auth/login' : '/auth/child-login', { method: 'POST', body: values });
    setToken(result.token, values.rememberDevice !== false);
    await loadSession();
    navigate(routeForDefault(APP.session.role), true);
    renderShell();
  } catch (error) {
    if (formEl) showFormErrors(formEl, error); else toast(error.message, 'error');
  } finally { if (submit) submit.disabled = false; }
}

function renderPasswordSetup(token) {
  appRoot.innerHTML = `<main class="auth-page"><section class="auth-card"><div class="auth-hero">${authBrand()}<img class="auth-character" src="/assets/murzala-portrait.png" alt="Мурзала"><div class="auth-copy"><h1>Настроим безопасный вход</h1><p>Ссылка одноразовая и действует 30 минут.</p></div></div><div class="auth-form-wrap">${authBrand()}<h2>Пароль ребёнка</h2><form class="form" id="setup-form"><div class="field"><label for="setup-pass">Новый пароль</label><input class="input" id="setup-pass" name="newPassword" type="password" minlength="10" required></div><div class="field"><label for="setup-pass2">Повтор пароля</label><input class="input" id="setup-pass2" name="passwordRepeat" type="password" minlength="10" required></div><div class="field"><label for="setup-device">Название устройства</label><input class="input" id="setup-device" name="deviceName" value="Моё устройство" required></div><button class="btn btn-primary" type="submit">Установить пароль и войти</button></form></div></section></main>`;
  appRoot.querySelector('#setup-form').addEventListener('submit', async event => {
    event.preventDefault(); const form = event.currentTarget; const values = formValues(form);
    if (values.newPassword !== values.passwordRepeat) return showFormErrors(form, { fieldErrors: { passwordRepeat: 'Пароли не совпадают' } });
    try {
      const result = await api('/auth/child-password/setup', { method: 'POST', body: { token, newPassword: values.newPassword, deviceName: values.deviceName } });
      setToken(result.token, true); history.replaceState(null, '', '/'); await loadSession(); navigate('today', true); renderShell();
    } catch (error) { showFormErrors(form, error); }
  });
}

function renderShell() {
  const role = APP.session.role;
  APP.route = parseRoute();
  const nav = NAV[role];
  const child = activeChild();
  const progress = APP.bootstrap?.progress || {};
  const childrenSelect = role === 'PARENT' ? `<select class="select" id="active-child-select" aria-label="Активный ребёнок">${APP.bootstrap.children.map(item => `<option value="${attr(item.id)}" ${item.id === APP.activeChildId ? 'selected' : ''}>${escapeHtml(item.displayName)}</option>`).join('')}</select>` : '';
  const navHtml = nav.map(([route, icon, label]) => `<button class="nav-item ${APP.route === route ? 'active' : ''}" data-route="${route}"><span class="nav-icon">${icon}</span><span>${label}</span></button>`).join('');
  appRoot.innerHTML = `<div class="app-shell">
    <header class="topbar">${authBrand()}${childrenSelect}<div class="topbar-spacer"></div><div class="connection" data-state="${APP.connection}"><span class="connection-dot"></span><span>${APP.connection === 'connected' ? 'Онлайн' : 'Переподключение…'}</span></div><div class="level-pill">✨ <strong data-top-xp>${progress.xp ?? 0} XP</strong></div><div class="balance-pill">⭐ <strong data-top-stars>${progress.stars ?? 0}</strong></div><button class="notification-button" data-notifications aria-label="Уведомления">🔔 <span class="badge-dot ${unreadNotificationsCount() ? '' : 'hidden'}" data-notification-count>${unreadNotificationsCount()}</span></button><button class="avatar-button" data-profile-menu><img src="/assets/murzala-portrait.png" alt=""><span>${escapeHtml(role === 'PARENT' ? APP.session.parent.displayName : child?.displayName || '')}</span></button></header>
    <aside class="sidebar"><nav class="nav-list" aria-label="Главная навигация">${navHtml}</nav><div class="sidebar-character"><img src="/assets/murzala-front.png" alt="Мурзала"><strong>Нужна пауза?</strong><p>Можно сделать паузу и вернуться к следующему шагу позже.</p></div></aside>
    <main class="main"><div class="page" id="screen">${skeleton(3)}</div></main>
    <nav class="mobile-nav" style="--mobile-count:${nav.length}" aria-label="Мобильная навигация">${navHtml}</nav>
  </div>`;
  appRoot.querySelectorAll('[data-route]').forEach(button => button.addEventListener('click', () => navigate(button.dataset.route)));
  appRoot.querySelector('#active-child-select')?.addEventListener('change', async event => {
    APP.activeChildId = event.target.value; localStorage.setItem('nextStepActiveChild', APP.activeChildId);
    await loadBootstrap(); updateTopbar(); await renderCurrentScreen();
  });
  appRoot.querySelector('[data-notifications]').addEventListener('click', openNotifications);
  appRoot.querySelector('[data-profile-menu]').addEventListener('click', () => openProfileMenu());
  renderCurrentScreen();
}

function unreadNotificationsCount() {
  if(APP.bootstrap?.counts?.unreadNotifications!==undefined)return Number(APP.bootstrap.counts.unreadNotifications||0);
  return Number(APP.bootstrap?.counts?.pendingAssignments || 0) + Number(APP.bootstrap?.counts?.pendingRuleRequests || 0) + Number(APP.bootstrap?.counts?.pendingOrders || 0) + Number(APP.bootstrap?.counts?.unreadChat || 0);
}
function updateTopbar() {
  const progress = APP.bootstrap?.progress || {};
  document.querySelector('[data-top-xp]')?.replaceChildren(document.createTextNode(`${progress.xp ?? 0} XP`));
  document.querySelector('[data-top-stars]')?.replaceChildren(document.createTextNode(String(progress.stars ?? 0)));
  const count = unreadNotificationsCount(); const badge = document.querySelector('[data-notification-count]');
  if (badge) { badge.textContent = count; badge.classList.toggle('hidden', !count); }
  updateConnection();
}
function openProfileMenu() {
  openDialog({ title: 'Профиль и сессия', body: `<div class="stack"><p>${escapeHtml(APP.session.role === 'PARENT' ? APP.session.parent.email : APP.session.child.login)}</p><button class="btn btn-ghost" data-change-password>Сменить пароль</button><button class="btn btn-danger" data-logout>Выйти</button></div>`, onOpen(wrapper, close) {
    wrapper.querySelector('[data-logout]').addEventListener('click', async () => { try { await api('/auth/logout', { method: 'POST' }); } catch {} close(); clearSession(); });
    wrapper.querySelector('[data-change-password]').addEventListener('click', () => { close(); openChangePassword(); });
  }});
}
function openChangePassword() {
  openDialog({ title: 'Смена пароля', body: `<form class="form" id="change-password-form"><div class="field"><label>Текущий пароль</label><input class="input" name="currentPassword" type="password" required></div><div class="field"><label>Новый пароль</label><input class="input" name="newPassword" type="password" minlength="10" required></div><div class="field"><label>Повтор нового пароля</label><input class="input" name="repeatPassword" type="password" minlength="10" required></div><button class="btn btn-primary" type="submit">Сохранить</button></form>`, onOpen(wrapper, close) {
    wrapper.querySelector('form').addEventListener('submit', async event => { event.preventDefault(); const values = formValues(event.currentTarget); if (values.newPassword !== values.repeatPassword) return showFormErrors(event.currentTarget, { fieldErrors: { repeatPassword: 'Пароли не совпадают' } }); try { await api(APP.session.role === 'PARENT' ? '/auth/change-password' : '/auth/change-child-password', { method: 'POST', body: values }); close(); toast('Пароль изменён.'); } catch (error) { showFormErrors(event.currentTarget, error); } });
  }});
}

async function openNotifications() {
  openDialog({ title: 'Уведомления', body: `<div id="notifications-list">${skeleton(2)}</div>`, footer: '<button class="btn btn-ghost" data-read-all>Прочитать все</button>', onOpen: async (wrapper, close) => {
    const list = wrapper.querySelector('#notifications-list');
    try {
      const items = await apiItems('/notifications');
      list.innerHTML = items.length ? `<div class="notification-list">${items.map(item => `<button class="notification-item ${item.readAt ? '' : 'unread'}" data-notification-id="${attr(item.id)}" data-target="${attr(item.target || '')}"><strong>${escapeHtml(item.title)}</strong><div>${escapeHtml(item.body)}</div><small>${formatDate(item.createdAt, true)}</small></button>`).join('')}</div>` : emptyState('🔔', 'Пока тихо', 'Новых уведомлений нет.');
      list.querySelectorAll('[data-notification-id]').forEach(button => button.addEventListener('click', async () => {
        await api(`/notifications/${button.dataset.notificationId}/read`, { method: 'POST' });await loadBootstrap();updateTopbar();
        button.classList.remove('unread');
        const target = button.dataset.target;
        if (target) {
          const parts = target.split('/').filter(Boolean);
          const route = parts[1];
          if (parts[0] === APP.session.role.toLowerCase() && NAV[APP.session.role].some(([key]) => key === route)) {
            APP.pendingDeepLink={route,entityId:parts[2]||''};close();navigate(route);
          }
        }
      }));
      wrapper.querySelector('[data-read-all]').addEventListener('click', async () => { await api('/notifications/read-all', { method: 'POST' }); list.querySelectorAll('.unread').forEach(el => el.classList.remove('unread')); await loadBootstrap();updateTopbar();toast('Все уведомления прочитаны.'); });
    } catch (error) { list.innerHTML = emptyState('⚠️', 'Не удалось загрузить', error.message); }
  }});
}

async function handleRoute() {
  if (!APP.session) return;
  APP.route = parseRoute();
  document.querySelectorAll('[data-route]').forEach(el => el.classList.toggle('active', el.dataset.route === APP.route));
  await renderCurrentScreen();
}
window.addEventListener('hashchange', handleRoute);
window.addEventListener('online', () => { APP.connection = 'reconnecting'; connectRealtime(); });
window.addEventListener('offline', () => { APP.connection = 'offline'; updateConnection(); });

async function renderCurrentScreen() {
  const screen = document.querySelector('#screen');
  if (!screen || !APP.session) return;
  if (APP.session.role === 'PARENT' && !APP.activeChildId && APP.route !== 'more') {
    screen.innerHTML = emptyState('🧒', 'Нет активного профиля ребёнка', 'Восстановите архивный профиль или создайте новый.', '<button class="btn btn-primary" data-open-children>Открыть управление детьми</button>');
    screen.querySelector('[data-open-children]').addEventListener('click', () => navigate('more'));
    return;
  }
  screen.innerHTML = skeleton(3);
  try {
    const key = `${APP.session.role}:${APP.route}`;
    const renderer = SCREENS[key] || SCREENS[`${APP.session.role}:${routeForDefault(APP.session.role)}`];
    await renderer(screen);
    await hydrateProtectedImages(screen);
    await openPendingDeepLink();
  } catch (error) {
    console.error(error);
    screen.innerHTML = emptyState('⚠️', 'Не удалось открыть экран', error.message || 'Попробуйте снова.', '<button class="btn btn-primary" data-retry>Повторить</button>');
    screen.querySelector('[data-retry]')?.addEventListener('click', renderCurrentScreen);
  }
}

async function openPendingDeepLink(){
  const pending=APP.pendingDeepLink;if(!pending||pending.route!==APP.route)return;APP.pendingDeepLink=null;
  if(!pending.entityId)return;
  if(APP.session.role==='PARENT'&&pending.route==='plan')await openParentAssignment(pending.entityId);
  else if(APP.session.role==='CHILD'&&pending.route==='today')await openChildAssignment(pending.entityId);
  else if(APP.session.role==='CHILD'&&pending.route==='map')await openChildSkillDetails(pending.entityId);
}

const SCREENS = {};

function pageHeader(title, subtitle, actions = '') {
  return `<header class="page-header"><div><h1>${escapeHtml(title)}</h1><p>${escapeHtml(subtitle)}</p></div><div class="header-actions">${actions}</div></header>`;
}
function assignmentCard(item, role = APP.session.role) {
  const actionLabel = role === 'CHILD'
    ? item.status === 'RETURNED' ? 'Отправить снова' : item.status === 'OPEN' ? 'Открыть задание' : 'Посмотреть'
    : item.status === 'SUBMITTED' ? 'Рассмотреть' : 'Открыть';
  return `<article class="card assignment-card" data-priority="${attr(item.priority)}">
    <div class="card-head"><div class="card-icon">${item.skill?.icon || SKILL_ICONS[item.skillKey] || '✨'}</div><div style="min-width:0;flex:1"><div class="meta-row"><span>${escapeHtml(item.skill?.name || item.skillKey)}</span>${item.type === 'LADDER' ? '<span>🪜 Ступень</span>' : '<span>Обычное</span>'}${item.dueTime ? `<span>🕒 ${escapeHtml(item.dueTime)}</span>` : '<span>Без времени</span>'}</div><h3 class="assignment-title">${escapeHtml(item.title)}</h3></div>${statusChip(item.status)}</div>
    <div class="assignment-criterion">${escapeHtml(item.completionCriterion || item.details || '')}</div>
    ${item.goal ? `<div class="card-subtitle">Цель: ${escapeHtml(item.goal.name)} · ${escapeHtml(item.ladderStep?.title || '')}</div>` : ''}
    <div class="meta-row" style="margin-top:12px">${rewardPills(item.xpReward, item.starsReward)}${item.requiresApproval ? '<span class="status">👤 Подтверждение взрослого</span>' : '<span class="status">⚡ Автозачёт</span>'}</div>
    <div class="card-actions"><button class="btn ${item.status === 'OPEN' || item.status === 'RETURNED' || item.status === 'SUBMITTED' ? 'btn-primary' : 'btn-ghost'}" data-assignment-open="${attr(item.id)}">${actionLabel}</button></div>
  </article>`;
}

SCREENS['PARENT:plan'] = async function renderParentPlan(screen) {
  APP.planDate ||= APP.bootstrap?.assignments?.[0]?.dueDate || todayIso();
  const assignments = await apiItems(`/assignments?childId=${encodeURIComponent(APP.activeChildId)}&dateFrom=${APP.planDate}&dateTo=${APP.planDate}`);
  const pending = assignments.filter(item => item.status === 'SUBMITTED');
  const rest = assignments.filter(item => item.status !== 'SUBMITTED');
  const weeklyFrom = new Date(APP.planDate); weeklyFrom.setDate(weeklyFrom.getDate() - 3);
  const weeklyTo = new Date(APP.planDate); weeklyTo.setDate(weeklyTo.getDate() + 3);
  const weekItems = await apiItems(`/assignments?childId=${encodeURIComponent(APP.activeChildId)}&dateFrom=${weeklyFrom.toISOString().slice(0,10)}&dateTo=${weeklyTo.toISOString().slice(0,10)}`);
  const counts = weekItems.reduce((acc, item) => (acc[item.status] = (acc[item.status] || 0) + 1, acc), {});
  screen.innerHTML = `${pageHeader('План', 'Задания, повторения и очередь подтверждений.', '<button class="btn btn-ghost" data-open-series>Серии</button><button class="btn btn-ghost" data-open-templates>Шаблоны</button><button class="btn btn-primary" data-create-assignment>＋ Новое задание</button>')}
    <div class="grid grid-4" style="margin-bottom:18px"><div class="stat-card"><div class="stat-label">Открыто за неделю</div><div class="stat-value">${counts.OPEN || 0}</div></div><div class="stat-card"><div class="stat-label">Ждут решения</div><div class="stat-value">${counts.SUBMITTED || 0}</div></div><div class="stat-card"><div class="stat-label">Подтверждено</div><div class="stat-value">${counts.APPROVED || 0}</div></div><div class="stat-card"><div class="stat-label">Возвращено</div><div class="stat-value">${counts.RETURNED || 0}</div></div></div>
    <section class="panel panel-pad"><div class="form-grid-3"><div class="field"><label for="plan-date">Дата</label><input class="input" id="plan-date" type="date" value="${attr(APP.planDate)}"></div><div class="field"><label for="plan-status">Статус</label><select class="select" id="plan-status"><option value="">Все</option><option value="OPEN">Открыто</option><option value="SUBMITTED">Ждёт подтверждения</option><option value="APPROVED">Подтверждено</option><option value="RETURNED">Возвращено</option></select></div><div class="field"><label for="plan-skill">Скилл</label><select class="select" id="plan-skill"><option value="">Все</option>${(APP.bootstrap.skills||[]).map(skill=>`<option value="${attr(skill.key)}">${skill.icon} ${escapeHtml(skill.shortName)}</option>`).join('')}</select></div><div class="field"><label for="plan-type">Тип</label><select class="select" id="plan-type"><option value="">Все</option><option value="GENERAL">Обычные</option><option value="LADDER">Ступени лестницы</option></select></div><div class="field"><span class="field-label">Быстрые действия</span><button class="btn btn-ghost" data-today>Перейти на сегодня</button></div></div></section>
    ${pending.length ? `<section style="margin-top:20px"><h2>Ожидают подтверждения <span class="status" data-status="PENDING">${pending.length}</span></h2><div class="grid grid-2">${pending.map(item => assignmentCard(item, 'PARENT')).join('')}</div></section>` : ''}
    <section style="margin-top:20px"><h2>Задания на ${formatDate(APP.planDate)}</h2>${rest.length ? `<div class="grid grid-2" id="plan-list">${rest.map(item => assignmentCard(item, 'PARENT')).join('')}</div>` : emptyState('📅', 'На этот день заданий нет', 'Создайте один понятный следующий шаг.', '<button class="btn btn-primary" data-create-assignment>Создать задание</button>')}</section>`;
  screen.querySelector('#plan-date').addEventListener('change', event => { APP.planDate = event.target.value; renderCurrentScreen(); });
  screen.querySelector('[data-today]').addEventListener('click', () => { APP.planDate = todayIso(); renderCurrentScreen(); });
  const applyPlanFilters=()=>{const status=screen.querySelector('#plan-status').value;const skill=screen.querySelector('#plan-skill').value;const type=screen.querySelector('#plan-type').value;screen.querySelectorAll('.assignment-card').forEach(card=>{const id=card.querySelector('[data-assignment-open]').dataset.assignmentOpen;const item=assignments.find(a=>a.id===id);card.classList.toggle('hidden',Boolean((status&&item.status!==status)||(skill&&item.skillKey!==skill)||(type&&item.type!==type)));});};
  screen.querySelector('#plan-status').addEventListener('change',applyPlanFilters);screen.querySelector('#plan-skill').addEventListener('change',applyPlanFilters);screen.querySelector('#plan-type').addEventListener('change',applyPlanFilters);
  screen.querySelectorAll('[data-create-assignment]').forEach(button => button.addEventListener('click', () => openAssignmentForm()));
  screen.querySelectorAll('[data-assignment-open]').forEach(button => button.addEventListener('click', () => openParentAssignment(button.dataset.assignmentOpen)));
  screen.querySelector('[data-open-templates]').addEventListener('click', openTemplatesDialog);
  screen.querySelector('[data-open-series]').addEventListener('click', openSeriesDialog);
};

async function openAssignmentForm(prefill = {}) {
  const skills = await api(`/children/${APP.activeChildId}/skills`);
  const goals = await apiItems(`/children/${APP.activeChildId}/goals?status=ACTIVE`);
  const child = activeChild();
  openDialog({
    title: prefill.id ? 'Редактировать задание' : 'Новое задание', wide: true,
    body: `<form class="form" id="assignment-form">
      <div class="form-grid"><div class="field"><label>Ребёнок</label><input class="input" value="${attr(child.displayName)}" disabled><input type="hidden" name="childProfileId" value="${attr(APP.activeChildId)}"></div><div class="field"><label for="assignment-type">Тип</label><select class="select" id="assignment-type" name="type"><option value="GENERAL">Обычное</option><option value="LADDER">Ступень лестницы</option></select></div></div>
      <div class="form-grid"><div class="field"><label for="assignment-skill">Скилл</label><select class="select" id="assignment-skill" name="skillKey">${skills.map(skill => `<option value="${skill.key}">${skill.icon} ${escapeHtml(skill.shortName)}</option>`).join('')}</select></div><div class="field ladder-field hidden"><label for="assignment-goal">Цель</label><select class="select" id="assignment-goal" name="goalId"></select></div></div>
      <div class="field ladder-field hidden"><label for="assignment-step">Ступень</label><select class="select" id="assignment-step" name="ladderStepId"></select></div>
      <div class="field"><label for="assignment-title">Название</label><input class="input" id="assignment-title" name="title" maxlength="120" required value="${attr(prefill.title || '')}"></div>
      <div class="form-grid"><div class="field"><label for="assignment-details">Подробности</label><textarea class="textarea" id="assignment-details" name="details" maxlength="1000">${escapeHtml(prefill.details || '')}</textarea></div><div class="field"><label for="assignment-criterion">Критерий выполнения</label><textarea class="textarea" id="assignment-criterion" name="completionCriterion" maxlength="500" required>${escapeHtml(prefill.completionCriterion || '')}</textarea></div></div>
      <div class="form-grid-3"><div class="field"><label>Дата</label><input class="input" type="date" name="dueDate" required value="${attr(prefill.dueDate || APP.planDate || todayIso())}"></div><div class="field"><label>Время</label><input class="input" type="time" name="dueTime" value="${attr(prefill.dueTime || '')}"></div><div class="field"><label>Длительность, мин</label><input class="input" type="number" min="1" max="240" name="estimateMinutes" value="${attr(prefill.estimateMinutes || '')}"></div></div>
      <div class="form-grid-3"><div class="field"><label>Приоритет</label><select class="select" name="priority"><option value="LOW">Низкий</option><option value="NORMAL" selected>Обычный</option><option value="HIGH">Высокий</option></select></div><div class="field"><label>XP</label><input class="input" type="number" name="xpReward" min="1" max="500" value="${attr(prefill.xpReward || 10)}" required></div><div class="field"><label>Звёзды</label><input class="input" type="number" name="starsReward" min="1" max="100" value="${attr(prefill.starsReward || 1)}" required></div></div>
      <div class="form-grid"><div class="field"><label>Доказательство</label><select class="select" name="evidenceMode"><option value="NONE">Не требуется</option><option value="OPTIONAL">Необязательно</option><option value="REQUIRED">Обязательно</option></select></div><div class="field"><label>Повторение</label><select class="select" id="assignment-recurrence" name="recurrenceKind"><option value="NONE">Нет</option><option value="DAILY">Ежедневно</option><option value="WEEKDAYS">По будням</option><option value="WEEKLY">Еженедельно</option><option value="CUSTOM">Свои дни</option></select></div></div>
      <div class="field recurrence-field hidden"><label>Повторять до</label><input class="input" type="date" name="untilDate" value="${attr(prefill.dueDate || APP.planDate || todayIso())}"></div>
      <div class="field custom-days hidden"><span class="field-label">Дни недели</span><div class="meta-row">${['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map((d,i) => `<label class="checkbox"><input type="checkbox" name="weekday" value="${i}"><span>${d}</span></label>`).join('')}</div></div>
      <div class="form-grid"><label class="checkbox"><input type="checkbox" name="requiresApproval" checked><span>Подтверждение взрослого</span></label><label class="checkbox"><input type="checkbox" name="saveAsTemplate"><span>Сохранить как шаблон</span></label></div>
      <div class="field template-field hidden"><label>Имя шаблона</label><input class="input" name="templateName" maxlength="80"></div>
      <div class="panel panel-pad"><strong>Итог</strong><p id="assignment-summary" class="card-subtitle"></p></div>
      <button class="btn btn-primary" type="submit">Сохранить задание</button>
    </form>`,
    onOpen(wrapper, close) {
      const form = wrapper.querySelector('#assignment-form');
      const type = form.querySelector('#assignment-type');
      const skill = form.querySelector('#assignment-skill');
      const goalSelect = form.querySelector('#assignment-goal');
      const stepSelect = form.querySelector('#assignment-step');
      const recurrence = form.querySelector('#assignment-recurrence');
      type.value = prefill.type || 'GENERAL';
      if (prefill.skillKey) skill.value = prefill.skillKey;
      form.elements.priority.value = prefill.priority || 'NORMAL';
      form.elements.evidenceMode.value = prefill.evidenceMode || 'NONE';
      recurrence.value = prefill.recurrence?.kind || prefill.recurrenceKind || 'NONE';
      form.elements.untilDate.value = prefill.recurrence?.untilDate || prefill.untilDate || form.elements.untilDate.value;
      form.elements.requiresApproval.checked = prefill.requiresApproval ?? true;
      const refreshGoals = () => {
        const filtered = goals.filter(goal => goal.skillKey === skill.value && goal.status === 'ACTIVE');
        goalSelect.innerHTML = filtered.map(goal => `<option value="${goal.id}">${escapeHtml(goal.name)}</option>`).join('');
        if (prefill.goalId && filtered.some(goal => goal.id === prefill.goalId)) goalSelect.value = prefill.goalId;
        refreshSteps();
      };
      const refreshSteps = () => {
        const goal = goals.find(goal => goal.id === goalSelect.value);
        if (!goal) { stepSelect.innerHTML = ''; return; }
        const currentId = goal.progress.currentStepId;
        const currentOrder = goal.steps.find(s => s.id === currentId)?.order ?? goal.steps.length;
        stepSelect.innerHTML = goal.steps.filter(step => step.order <= currentOrder && !step.isCompleted).map(step => `<option value="${step.id}" data-xp="${step.suggestedXp}" data-stars="${step.suggestedStars}">${step.order + 1}. ${escapeHtml(step.title)}</option>`).join('');
        if (prefill.ladderStepId && goal.steps.some(step => step.id === prefill.ladderStepId)) stepSelect.value = prefill.ladderStepId;
        applyStepDefaults();
      };
      const applyStepDefaults = () => {
        const option = stepSelect.selectedOptions[0]; if (option) { form.elements.xpReward.value = option.dataset.xp; form.elements.starsReward.value = option.dataset.stars; if (!form.elements.title.value) form.elements.title.value = option.textContent.replace(/^\d+\.\s*/, ''); }
      };
      const updateConditional = () => {
        const ladder = type.value === 'LADDER'; wrapper.querySelectorAll('.ladder-field').forEach(el => el.classList.toggle('hidden', !ladder)); form.elements.requiresApproval.checked ||= ladder; form.elements.requiresApproval.disabled = ladder;
        wrapper.querySelectorAll('.recurrence-field').forEach(el => el.classList.toggle('hidden', recurrence.value === 'NONE'));
        wrapper.querySelector('.custom-days').classList.toggle('hidden', recurrence.value !== 'CUSTOM');
        wrapper.querySelector('.template-field').classList.toggle('hidden', !form.elements.saveAsTemplate.checked);
        updateSummary();
      };
      const updateSummary = () => { wrapper.querySelector('#assignment-summary').textContent = `${child.displayName} · ${form.elements.dueDate.value || 'без даты'} · ${skill.selectedOptions[0]?.textContent || ''} · +${form.elements.xpReward.value || 0} XP · +${form.elements.starsReward.value || 0} ⭐ · ${form.elements.requiresApproval.checked ? 'после подтверждения' : 'автозачёт'}`; };
      type.addEventListener('change', updateConditional); skill.addEventListener('change', refreshGoals); goalSelect.addEventListener('change', refreshSteps); stepSelect.addEventListener('change', applyStepDefaults); recurrence.addEventListener('change', updateConditional); form.elements.saveAsTemplate.addEventListener('change', updateConditional); form.addEventListener('input', updateSummary);
      refreshGoals();
      if (prefill.xpReward) form.elements.xpReward.value = prefill.xpReward;
      if (prefill.starsReward) form.elements.starsReward.value = prefill.starsReward;
      if (Array.isArray(prefill.recurrence?.weekdays)) form.querySelectorAll('[name="weekday"]').forEach(input => { input.checked = prefill.recurrence.weekdays.includes(Number(input.value)); });
      updateConditional();
      form.addEventListener('submit', async event => {
        event.preventDefault(); const values = formValues(form); const submit = form.querySelector('[type="submit"]'); submit.disabled = true;
        const weekdays = Array.from(form.querySelectorAll('[name="weekday"]:checked')).map(input => Number(input.value));
        const body = {
          childProfileId: values.childProfileId, type: values.type, skillKey: values.skillKey, goalId: values.type === 'LADDER' ? values.goalId : undefined,
          ladderStepId: values.type === 'LADDER' ? values.ladderStepId : undefined, title: values.title, details: values.details,
          completionCriterion: values.completionCriterion, dueDate: values.dueDate, dueTime: values.dueTime || undefined,
          estimateMinutes: values.estimateMinutes ? Number(values.estimateMinutes) : undefined, priority: values.priority,
          xpReward: Number(values.xpReward), starsReward: Number(values.starsReward), requiresApproval: values.requiresApproval,
          evidenceMode: values.evidenceMode, allowedEvidenceTypes: values.evidenceMode === 'NONE' ? [] : ['COMMENT','PHOTO','PDF','FILE','AUDIO'],
          recurrence: { kind: values.recurrenceKind, untilDate: values.recurrenceKind === 'NONE' ? undefined : values.untilDate, weekdays },
          saveAsTemplate: values.saveAsTemplate, templateName: values.saveAsTemplate ? values.templateName : undefined,
        };
        try {
          if (prefill.id) {
            await api(`/assignments/${prefill.id}`, { method: 'PATCH', body: { title: body.title, details: body.details, completionCriterion: body.completionCriterion, dueDate: body.dueDate, dueTime: body.dueTime, estimateMinutes: body.estimateMinutes, priority: body.priority, xpReward: body.xpReward, starsReward: body.starsReward, expectedRevision: prefill.revision } });
          } else {
            await api('/assignments', { method: 'POST', body, idempotent: true });
          }
          close(); toast(prefill.id ? 'Задание обновлено.' : 'Задание создано.'); await loadBootstrap(); renderCurrentScreen(); updateTopbar();
        }
        catch (error) { showFormErrors(form, error); } finally { submit.disabled = false; }
      });
    }
  });
}

async function openParentAssignment(id) {
  const item = await api(`/assignments/${id}`);
  const submissions = await api(`/assignments/${id}/submissions`);
  const latest = submissions.at(-1);
  const filesHtml = latest?.files?.length ? `<div class="grid grid-3">${latest.files.map(file => `<div>${filePreview(file)}<div class="card-subtitle">${escapeHtml(file.originalName)}</div></div>`).join('')}</div>` : '<p class="card-subtitle">Файлы не приложены.</p>';
  let actions = '';
  if (item.status === 'SUBMITTED') actions = '<button class="btn btn-danger" data-return>Вернуть</button><button class="btn btn-success" data-approve>Подтвердить и начислить</button>';
  else if (['OPEN','RETURNED','DECLINED'].includes(item.status)) actions = '<button class="btn btn-ghost" data-edit-assignment>Редактировать</button><button class="btn btn-danger" data-cancel>Отменить</button><button class="btn btn-ghost" data-skip>Пропустить</button><button class="btn btn-primary" data-reschedule>Перенести</button>';
  openDialog({ title: item.title, wide: true, body: `<div class="stack"><div class="meta-row">${statusChip(item.status)}${rewardPills(item.xpReward,item.starsReward)}<span>${escapeHtml(item.skill.name)}</span></div><div class="panel panel-pad"><h3>Что нужно сделать</h3><p>${escapeHtml(item.details || 'Без дополнительных подробностей')}</p><strong>Критерий</strong><p>${escapeHtml(item.completionCriterion)}</p></div>${item.goal ? `<div class="panel panel-pad"><strong>Цель:</strong> ${escapeHtml(item.goal.name)}<br><strong>Ступень:</strong> ${escapeHtml(item.ladderStep?.title || '')}</div>` : ''}<div class="panel panel-pad"><h3>Последняя отправка</h3><p>${escapeHtml(latest?.childComment || 'Комментария нет.')}</p>${filesHtml}</div></div>`, footer: actions, onOpen(wrapper, close) {
    wrapper.querySelector('[data-approve]')?.addEventListener('click', async () => {
      const comment = prompt('Комментарий взрослого (необязательно):', '') ?? ''; try { await api(`/assignments/${id}/approve`, { method:'POST', body:{comment}, idempotent:true }); close(); toast('Задание подтверждено.'); await loadBootstrap(); renderCurrentScreen(); updateTopbar(); } catch(error) { toast(error.message,'error'); }
    });
    wrapper.querySelector('[data-return]')?.addEventListener('click', async () => {
      const reason = prompt('Почему вернуть задание?'); if (!reason) return; try { await api(`/assignments/${id}/return`, { method:'POST', body:{reason}, idempotent:true }); close(); toast('Задание возвращено.'); renderCurrentScreen(); } catch(error) { toast(error.message,'error'); }
    });
    wrapper.querySelector('[data-edit-assignment]')?.addEventListener('click', () => { close(); openAssignmentForm(item); });
    wrapper.querySelector('[data-skip]')?.addEventListener('click', async () => { if (!await confirmDialog('Пропустить задание','Награда и штраф не начисляются.','Пропустить')) return; await api(`/assignments/${id}/skip`, { method:'POST', body:{}, idempotent:true }); close(); renderCurrentScreen(); });
    wrapper.querySelector('[data-cancel]')?.addEventListener('click', async () => { if (!await confirmDialog('Отменить задание','Отмена терминальна и не создаёт штраф.','Отменить',true)) return; await api(`/assignments/${id}/cancel`, { method:'POST', body:{}, idempotent:true }); close(); renderCurrentScreen(); });
    wrapper.querySelector('[data-reschedule]')?.addEventListener('click', () => {
      const dueDate = prompt('Новая дата YYYY-MM-DD', item.dueDate); if (!dueDate) return; api(`/assignments/${id}/reschedule`, { method:'POST', body:{dueDate,reopenDeclined:true}, idempotent:true }).then(() => { close(); toast('Задание перенесено.'); renderCurrentScreen(); }).catch(error => toast(error.message,'error'));
    });
  }});
}

async function openTemplatesDialog() {
  const templates = await api(`/assignment-templates?childId=${encodeURIComponent(APP.activeChildId)}`);
  const skillOptions = [...new Set(templates.map(t => t.fields?.skillKey).filter(Boolean))];
  openDialog({ title:'Шаблоны заданий', wide:true, body: `<div class="form-grid"><div class="field"><label>Поиск</label><input class="input" data-template-search placeholder="Название шаблона или задания"></div><div class="field"><label>Скилл</label><select class="select" data-template-skill><option value="">Все</option>${skillOptions.map(key=>`<option value="${attr(key)}">${escapeHtml(key)}</option>`).join('')}</select></div></div><div id="template-list"></div>`, onOpen(wrapper,close) {
    const list=wrapper.querySelector('#template-list');
    const render=()=>{
      const query=wrapper.querySelector('[data-template-search]').value.trim().toLowerCase();
      const skill=wrapper.querySelector('[data-template-skill]').value;
      const filtered=templates.filter(t=>(!skill||t.fields?.skillKey===skill)&&(!query||`${t.name} ${t.fields?.title||''}`.toLowerCase().includes(query)));
      list.innerHTML=filtered.length?`<div class="grid grid-2">${filtered.map(t=>`<article class="card" data-template-card="${attr(t.id)}"><h3>${escapeHtml(t.name)}</h3><p>${escapeHtml(t.fields?.title||'')}</p><div class="meta-row"><span>${escapeHtml(t.fields?.skillKey||'Без скилла')}</span></div><div class="card-actions"><button class="btn btn-primary" data-use-template="${attr(t.id)}">Создать задание</button><button class="btn btn-ghost" data-edit-template="${attr(t.id)}">Переименовать</button><button class="btn btn-ghost" data-copy-template="${attr(t.id)}">Дублировать</button><button class="btn btn-danger" data-archive-template="${attr(t.id)}">В архив</button></div></article>`).join('')}</div>`:emptyState('📄','Ничего не найдено','Измените поиск или сохраните форму задания как шаблон.');
      list.querySelectorAll('[data-use-template]').forEach(button=>button.addEventListener('click',()=>{const t=templates.find(x=>x.id===button.dataset.useTemplate);close();openAssignmentForm(t.fields||{});}));
      list.querySelectorAll('[data-edit-template]').forEach(button=>button.addEventListener('click',async()=>{const t=templates.find(x=>x.id===button.dataset.editTemplate);const name=prompt('Название шаблона',t.name);if(!name?.trim())return;const updated=await api(`/assignment-templates/${t.id}`,{method:'PATCH',body:{name:name.trim(),expectedRevision:t.revision}});Object.assign(t,updated);render();toast('Шаблон обновлён.');}));
      list.querySelectorAll('[data-copy-template]').forEach(button=>button.addEventListener('click',async()=>{const t=templates.find(x=>x.id===button.dataset.copyTemplate);const copy=await api('/assignment-templates',{method:'POST',body:{name:`${t.name} — копия`,childProfileId:t.childProfileId,fields:t.fields},idempotent:true});templates.push(copy);render();toast('Копия создана.');}));
      list.querySelectorAll('[data-archive-template]').forEach(button=>button.addEventListener('click',async()=>{await api(`/assignment-templates/${button.dataset.archiveTemplate}/archive`,{method:'POST',idempotent:true});const index=templates.findIndex(t=>t.id===button.dataset.archiveTemplate);if(index>=0)templates.splice(index,1);render();toast('Шаблон архивирован.');}));
    };
    wrapper.querySelector('[data-template-search]').addEventListener('input',render);
    wrapper.querySelector('[data-template-skill]').addEventListener('change',render);
    render();
  }});
}

async function openSeriesDialog() {
  const series = await apiItems(`/assignment-series?childId=${encodeURIComponent(APP.activeChildId)}`);
  const labels={DAILY:'Ежедневно',WEEKDAYS:'По будням',WEEKLY:'Еженедельно',CUSTOM:'Свои дни'};
  openDialog({title:'Серии заданий',wide:true,body:series.length?`<div class="grid grid-2">${series.map(item=>`<article class="card" data-series-card="${attr(item.id)}"><div class="card-head"><div style="flex:1"><h3>${escapeHtml(item.template?.title||'Серия')}</h3><div class="card-subtitle">${escapeHtml(labels[item.recurrence?.kind]||item.recurrence?.kind||'Без повторения')} · до ${formatDate(item.recurrence?.untilDate)}</div></div>${statusChip(item.status)}</div><div class="card-actions"><button class="btn btn-primary" data-edit-series="${attr(item.id)}">Редактировать</button><button class="btn btn-danger" data-archive-series="${attr(item.id)}">Завершить серию</button></div></article>`).join('')}</div>`:emptyState('🔁','Активных серий нет','Создайте задание с повторением.'),onOpen(wrapper,close){
    wrapper.querySelectorAll('[data-edit-series]').forEach(button=>button.addEventListener('click',()=>{const item=series.find(x=>x.id===button.dataset.editSeries);close();openSeriesForm(item);}));
    wrapper.querySelectorAll('[data-archive-series]').forEach(button=>button.addEventListener('click',async()=>{if(!await confirmDialog('Завершить серию','Уже созданные задания сохранятся.','Завершить',true))return;await api(`/assignment-series/${button.dataset.archiveSeries}/archive`,{method:'POST',idempotent:true});button.closest('.card').remove();toast('Серия завершена.');}));
  }});
}

function openSeriesForm(item){
  const recurrence=item.recurrence||{};const template=item.template||{};
  openDialog({title:'Редактировать серию',body:`<form class="form" id="series-form"><div class="field"><label>Название задания</label><input class="input" name="title" value="${attr(template.title||'')}" maxlength="120" required></div><div class="form-grid"><div class="field"><label>Повторение</label><select class="select" name="kind"><option value="DAILY">Ежедневно</option><option value="WEEKDAYS">По будням</option><option value="WEEKLY">Еженедельно</option><option value="CUSTOM">Свои дни</option></select></div><div class="field"><label>До даты</label><input class="input" type="date" name="untilDate" value="${attr(recurrence.untilDate||template.dueDate)}" required></div></div><div class="field"><span class="field-label">Дни для своего расписания</span><div class="meta-row">${['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map((day,index)=>`<label class="checkbox"><input type="checkbox" name="weekday" value="${index}" ${(recurrence.weekdays||[]).map(Number).includes(index)?'checked':''}><span>${day}</span></label>`).join('')}</div></div><div class="form-grid-3"><div class="field"><label>Время</label><input class="input" type="time" name="dueTime" value="${attr(template.dueTime||'')}"></div><div class="field"><label>XP</label><input class="input" type="number" name="xpReward" min="1" max="500" value="${attr(template.xpReward||10)}"></div><div class="field"><label>Звёзды</label><input class="input" type="number" name="starsReward" min="1" max="100" value="${attr(template.starsReward||1)}"></div></div><button class="btn btn-primary" type="submit">Обновить будущие задания</button></form>`,onOpen(wrapper,close){const form=wrapper.querySelector('#series-form');form.elements.kind.value=recurrence.kind||'DAILY';form.addEventListener('submit',async event=>{event.preventDefault();const values=formValues(form);try{await api(`/assignment-series/${item.id}`,{method:'PATCH',body:{title:values.title,dueTime:values.dueTime,xpReward:Number(values.xpReward),starsReward:Number(values.starsReward),recurrence:{kind:values.kind,untilDate:values.untilDate,weekdays:Array.from(form.querySelectorAll('[name="weekday"]:checked')).map(el=>Number(el.value))},scope:'FUTURE',expectedRevision:item.revision},idempotent:true});close();toast('Серия и будущие задания обновлены.');renderCurrentScreen();}catch(error){showFormErrors(form,error);}});}});
}

SCREENS['PARENT:skills'] = async function renderParentSkills(screen) {
  const skills = await api(`/children/${APP.activeChildId}/skills`);
  screen.innerHTML = `${pageHeader('Скиллы', 'Шесть направлений, цели, лестницы и уровни.', '<button class="btn btn-primary" data-create-goal>＋ Создать цель</button>')}
    <div class="grid grid-3">${skills.map(skill => `<article class="card skill-card" data-skill="${skill.key}"><div><div class="card-head"><div class="card-icon">${skill.iconAsset?.fileId ? `<img src="${attr(skill.iconAsset.thumbnailUrl)}" alt="">` : skill.icon}</div><div style="flex:1"><h2 class="card-title">${escapeHtml(skill.displayName)}</h2><div class="card-subtitle">Уровень ${skill.currentLevel} · ${escapeHtml(skill.levelName)}</div></div></div><p class="card-body">${escapeHtml(skill.description)}</p></div><div><div class="meta-row"><span>${skill.completedGoals} завершённых целей</span><span>${skill.activeGoals} в работе</span></div>${progressBar(skill.currentLevel === 5 ? 100 : skill.nextThreshold ? skill.completedGoals/skill.nextThreshold*100 : 0, skill.displayName)}<div class="card-actions"><button class="btn btn-primary" data-open-skill="${skill.key}">Открыть</button><button class="btn btn-ghost" data-goal-skill="${skill.key}">Добавить цель</button><button class="btn btn-ghost" data-config-skill="${skill.key}">Настроить</button></div></div></article>`).join('')}</div>`;
  screen.querySelector('[data-create-goal]').addEventListener('click', () => openGoalForm(skills));
  screen.querySelectorAll('[data-goal-skill]').forEach(button => button.addEventListener('click', () => openGoalForm(skills, button.dataset.goalSkill)));
  screen.querySelectorAll('[data-open-skill]').forEach(button => button.addEventListener('click', () => openSkillDetails(button.dataset.openSkill)));
  screen.querySelectorAll('[data-config-skill]').forEach(button => button.addEventListener('click', () => openSkillConfig(button.dataset.configSkill)));
};

async function openSkillDetails(skillKey) {
  const data = await api(`/children/${APP.activeChildId}/skills/${skillKey}/progress`);
  const skill = data.skill;
  const goalCard = goal => `<article class="card"><div class="card-head"><div class="card-icon">🪜</div><div style="flex:1"><h3 class="card-title">${escapeHtml(goal.name)}</h3><div class="card-subtitle">${escapeHtml(goal.ladderName)} · ${goal.progress.completedSteps}/${goal.progress.totalSteps} ступеней</div></div>${statusChip(goal.status)}</div><div style="margin-top:12px">${progressBar(goal.progress.progressPercent,goal.name)}</div><div class="step-list" style="margin-top:14px">${goal.progress.steps.map(step => `<div class="step ${step.isCompleted ? 'done' : step.id !== goal.progress.currentStepId ? 'future' : ''}"><div class="step-number">${step.isCompleted ? '✓' : step.order+1}</div><div><strong>${escapeHtml(step.title)}</strong><div class="card-subtitle">${step.completedRepetitions}/${step.requiredRepetitions} повторений</div></div></div>`).join('')}</div><div class="card-actions">${goal.status==='ACTIVE'?`<button class="btn btn-primary" data-task-for-goal="${goal.id}">Создать задание ступени</button><button class="btn btn-ghost" data-edit-goal="${goal.id}">Редактировать</button><button class="btn btn-danger" data-archive-goal="${goal.id}">Архивировать</button>`:goal.status==='ARCHIVED'?`<button class="btn btn-success" data-restore-goal="${goal.id}">Восстановить</button>`:''}</div></article>`;
  openDialog({ title: skill.displayName, wide:true, body:`<div class="panel panel-pad"><p>${escapeHtml(skill.description)}</p><div class="levels">${skill.levelNames.map((name,index)=>`<div class="level-node ${index+1<skill.currentLevel?'done':index+1===skill.currentLevel?'current done':''}" title="${attr(name)}">${index+1}</div>`).join('')}</div><p class="card-subtitle">Завершено ${skill.completedGoals} целей · следующий порог ${skill.nextThreshold ?? 'максимум'}</p></div><h3>В работе</h3>${data.activeGoals.length ? `<div class="grid grid-2">${data.activeGoals.map(goalCard).join('')}</div>` : emptyState('🌱','Целей пока нет','Добавьте первую цель с понятной лестницей.')}${data.completedGoals.length ? `<h3>Завершено</h3><div class="grid grid-2">${data.completedGoals.map(goalCard).join('')}</div>` : ''}${data.archivedGoals?.length ? `<h3>Архив</h3><div class="grid grid-2">${data.archivedGoals.map(goalCard).join('')}</div>` : ''}`, footer:`<button class="btn btn-primary" data-add-goal>＋ Добавить цель</button>`, onOpen(wrapper,close) {
    wrapper.querySelector('[data-add-goal]').addEventListener('click', async()=>{close();const skills=await api(`/children/${APP.activeChildId}/skills`);openGoalForm(skills,skillKey);});
    wrapper.querySelectorAll('[data-task-for-goal]').forEach(button=>button.addEventListener('click',()=>{const goal=data.activeGoals.find(g=>g.id===button.dataset.taskForGoal);close();const current=goal.progress.steps.find(s=>s.id===goal.progress.currentStepId);openAssignmentForm({type:'LADDER',skillKey,goalId:goal.id,ladderStepId:current?.id,title:current?.title,details:current?.instruction,completionCriterion:current?.completionCriterion,xpReward:current?.suggestedXp,starsReward:current?.suggestedStars});}));
    wrapper.querySelectorAll('[data-edit-goal]').forEach(button=>button.addEventListener('click',async()=>{const goal=await api(`/goals/${button.dataset.editGoal}`);const skills=await api(`/children/${APP.activeChildId}/skills`);close();openGoalForm(skills,goal.skillKey,goal);}));
    wrapper.querySelectorAll('[data-archive-goal]').forEach(button=>button.addEventListener('click',async()=>{if(!await confirmDialog('Архивировать цель','Прогресс сохранится, новые задания создать будет нельзя.','Архивировать',true))return;await api(`/goals/${button.dataset.archiveGoal}/archive`,{method:'POST',body:{},idempotent:true});button.closest('.card').remove();toast('Цель архивирована.');}));
    wrapper.querySelectorAll('[data-restore-goal]').forEach(button=>button.addEventListener('click',async()=>{await api(`/goals/${button.dataset.restoreGoal}/restore`,{method:'POST',body:{},idempotent:true});close();toast('Цель восстановлена.');openSkillDetails(skillKey);}));
  }});
}

function goalStepFields(index, step = {}) {
  return `<div class="card goal-step" data-step-index="${index}" data-step-id="${attr(step.id || '')}"><div class="card-head"><div class="step-number">${index+1}</div><div style="flex:1"><strong>Ступень ${index+1}</strong></div><button class="btn btn-small btn-ghost" type="button" data-step-up>↑</button><button class="btn btn-small btn-ghost" type="button" data-step-down>↓</button><button class="btn btn-small btn-danger" type="button" data-step-remove>Удалить</button></div><div class="form" style="margin-top:12px"><div class="field"><label>Название</label><input class="input" name="stepTitle" value="${attr(step.title||'')}" maxlength="100" required></div><div class="form-grid"><div class="field"><label>Инструкция ребёнку</label><textarea class="textarea" name="stepInstruction" maxlength="1000" required>${escapeHtml(step.instruction||'')}</textarea></div><div class="field"><label>Критерий готовности</label><textarea class="textarea" name="stepCriterion" maxlength="500" required>${escapeHtml(step.completionCriterion||'')}</textarea></div></div><div class="form-grid-3"><div class="field"><label>Повторений</label><input class="input" type="number" name="stepRepetitions" min="1" max="20" value="${attr(step.requiredRepetitions||1)}" required></div><div class="field"><label>Рекомендуемые XP</label><input class="input" type="number" name="stepXp" min="1" max="500" value="${attr(step.suggestedXp||15)}" required></div><div class="field"><label>Рекомендуемые звёзды</label><input class="input" type="number" name="stepStars" min="1" max="100" value="${attr(step.suggestedStars||1)}" required></div></div></div></div>`;
}

function openGoalForm(skills, selectedSkill = '', goal = null) {
  let stepCounter = goal?.steps?.length || 1;
  const initialSteps = goal?.steps?.length ? goal.steps : [{}];
  openDialog({ title:goal ? 'Редактировать цель и лестницу' : 'Новая цель и лестница', wide:true, body:`<form class="form" id="goal-form"><div class="form-grid"><div class="field"><label>Скилл</label><select class="select" name="skillKey" ${goal ? 'disabled' : ''}>${skills.map(skill=>`<option value="${skill.key}" ${skill.key===(goal?.skillKey || selectedSkill)?'selected':''}>${skill.icon} ${escapeHtml(skill.shortName)}</option>`).join('')}</select></div><div class="field"><label>Название цели</label><input class="input" name="name" value="${attr(goal?.name || '')}" maxlength="80" required></div></div><div class="form-grid"><div class="field"><label>Описание</label><textarea class="textarea" name="description" maxlength="1000">${escapeHtml(goal?.description || '')}</textarea></div><div class="field"><label>Заметка взрослого</label><textarea class="textarea" name="privateNote" maxlength="1000">${escapeHtml(goal?.privateNote || '')}</textarea></div></div><div class="field"><label>Название лестницы</label><input class="input" name="ladderName" value="${attr(goal?.ladderName || 'Лестница маленьких шагов')}" maxlength="100" required></div><div class="card-head"><h3 style="flex:1">Ступени</h3><button class="btn btn-ghost" type="button" data-add-step>＋ Ступень</button></div><div class="stack" id="goal-steps">${initialSteps.map((step,index)=>goalStepFields(index,step)).join('')}</div><button class="btn btn-primary" type="submit">${goal ? 'Сохранить изменения' : 'Создать цель'}</button></form>`, onOpen(wrapper,close) {
    const form=wrapper.querySelector('#goal-form'); const stepsContainer=wrapper.querySelector('#goal-steps');
    const renumber=()=>{Array.from(stepsContainer.children).forEach((el,index)=>{el.dataset.stepIndex=index;el.querySelector('.step-number').textContent=index+1;el.querySelector('strong').textContent=`Ступень ${index+1}`;});};
    const bindStep=el=>{el.querySelector('[data-step-remove]').addEventListener('click',()=>{if(stepsContainer.children.length<=1)return toast('Нужна хотя бы одна ступень.','error');el.remove();renumber();});el.querySelector('[data-step-up]').addEventListener('click',()=>{const prev=el.previousElementSibling;if(prev)stepsContainer.insertBefore(el,prev);renumber();});el.querySelector('[data-step-down]').addEventListener('click',()=>{const next=el.nextElementSibling;if(next)stepsContainer.insertBefore(next,el);renumber();});};
    stepsContainer.querySelectorAll('.goal-step').forEach(bindStep);
    wrapper.querySelector('[data-add-step]').addEventListener('click',()=>{if(stepsContainer.children.length>=20)return toast('Максимум 20 ступеней.','error');const temp=document.createElement('div');temp.innerHTML=goalStepFields(stepCounter++);const el=temp.firstElementChild;stepsContainer.appendChild(el);bindStep(el);renumber();el.querySelector('input').focus();});
    form.addEventListener('submit',async event=>{event.preventDefault();const values=formValues(form);const steps=Array.from(stepsContainer.children).map(el=>({id:el.dataset.stepId||undefined,title:el.querySelector('[name="stepTitle"]').value,instruction:el.querySelector('[name="stepInstruction"]').value,completionCriterion:el.querySelector('[name="stepCriterion"]').value,requiredRepetitions:Number(el.querySelector('[name="stepRepetitions"]').value),suggestedXp:Number(el.querySelector('[name="stepXp"]').value),suggestedStars:Number(el.querySelector('[name="stepStars"]').value)}));const normalizedTitles=steps.map(step=>step.title.trim().toLocaleLowerCase('ru'));if(new Set(normalizedTitles).size!==normalizedTitles.length&&!confirm('В лестнице есть одинаковые названия ступеней. Всё равно сохранить?'))return;const submit=form.querySelector('[type="submit"]');submit.disabled=true;try{if(goal){await api(`/goals/${goal.id}/ladder`,{method:'PUT',body:{name:values.name,description:values.description,privateNote:values.privateNote,ladderName:values.ladderName,steps,expectedRevision:goal.revision,confirmProgressChange:true},idempotent:true});}else{await api(`/children/${APP.activeChildId}/goals`,{method:'POST',body:{skillKey:values.skillKey,name:values.name,description:values.description,privateNote:values.privateNote,ladderName:values.ladderName,steps},idempotent:true});}close();toast(goal?'Цель обновлена.':'Цель создана.');await loadBootstrap();renderCurrentScreen();}catch(error){showFormErrors(form,error);}finally{submit.disabled=false;}});
  }});
}

async function openSkillConfig(skillKey) {
  const skill=await api(`/children/${APP.activeChildId}/skills/${skillKey}`);
  openDialog({title:`Настроить: ${skill.displayName}`,wide:true,body:`<form class="form" id="skill-config-form"><div class="form-grid"><div class="field"><label>Название зоны</label><input class="input" name="displayName" value="${attr(skill.displayName)}" maxlength="40" required></div><div class="field"><label>Короткое название</label><input class="input" name="shortName" value="${attr(skill.shortName)}" maxlength="40" required></div></div><div class="field"><label>Описание</label><textarea class="textarea" name="description" maxlength="300">${escapeHtml(skill.description)}</textarea></div><div class="form-grid"><div class="field file-drop"><label>Иконка скилла</label><input type="file" name="iconFile" accept="image/jpeg,image/png,image/webp,image/heic"><div class="upload-progress"><span data-icon-progress></span></div><label class="checkbox"><input type="checkbox" name="removeIcon"><span>Вернуть стандартную иконку</span></label></div><div class="field file-drop"><label>Фон зоны</label><input type="file" name="backgroundFile" accept="image/jpeg,image/png,image/webp,image/heic"><div class="upload-progress"><span data-bg-progress></span></div><label class="checkbox"><input type="checkbox" name="removeMapBackground"><span>Вернуть стандартный фон</span></label></div></div><h3>Пять уровней</h3><div class="stack">${skill.levelNames.map((name,index)=>`<div class="form-grid"><div class="field"><label>Уровень ${index+1}</label><input class="input" name="levelName" value="${attr(name)}" required></div><div class="field"><label>Порог завершённых целей</label><input class="input" type="number" name="threshold" value="${skill.thresholds[index]}" min="1" max="999" required></div></div>`).join('')}</div><div class="form-grid"><div class="field"><label>Цвет</label><select class="select" name="color">${['lime','blue','orange','violet','amber','green','cyan','pink'].map(c=>`<option value="${c}" ${skill.color===c?'selected':''}>${c}</option>`).join('')}</select></div><div class="field"><label>Порядок</label><input class="input" type="number" name="order" value="${skill.order}" min="0" max="99"></div></div><button class="btn btn-primary" type="submit">Сохранить настройки</button></form>`,footer:'<button class="btn btn-danger" data-reset-skill>Вернуть настройки по умолчанию</button>',onOpen(wrapper,close){
    const form=wrapper.querySelector('form');
    form.addEventListener('submit',async event=>{event.preventDefault();const submit=form.querySelector('[type="submit"]');submit.disabled=true;try{let iconFileId, mapBackgroundFileId;const icon=form.elements.iconFile.files[0];const bg=form.elements.backgroundFile.files[0];if(icon)iconFileId=(await uploadFile(icon,'GRAPHIC_ASSET',wrapper.querySelector('[data-icon-progress]'))).id;if(bg)mapBackgroundFileId=(await uploadFile(bg,'GRAPHIC_ASSET',wrapper.querySelector('[data-bg-progress]'))).id;const levelNames=Array.from(form.querySelectorAll('[name="levelName"]')).map(input=>input.value);const thresholds=Array.from(form.querySelectorAll('[name="threshold"]')).map(input=>Number(input.value));const values=formValues(form);await api(`/children/${APP.activeChildId}/skills/${skillKey}`,{method:'PATCH',body:{displayName:values.displayName,shortName:values.shortName,description:values.description,color:values.color,order:Number(values.order),levelNames,thresholds,iconFileId,mapBackgroundFileId,removeIcon:values.removeIcon,removeMapBackground:values.removeMapBackground,expectedRevision:skill.revision,confirmLevelDecrease:true}});close();toast('Настройки сохранены.');renderCurrentScreen();}catch(error){showFormErrors(form,error);}finally{submit.disabled=false;}});
    wrapper.querySelector('[data-reset-skill]').addEventListener('click',async()=>{if(!await confirmDialog('Сбросить настройки','Пользовательские изображения будут отвязаны, прогресс сохранится.','Сбросить',true))return;await api(`/children/${APP.activeChildId}/skills/${skillKey}/reset`,{method:'POST',body:{confirmation:true},idempotent:true});close();toast('Настройки сброшены.');renderCurrentScreen();});
  }});
}

SCREENS['PARENT:rules'] = async function renderParentRules(screen) {
  const [rules, violations, goals] = await Promise.all([
    api(`/rules?childId=${encodeURIComponent(APP.activeChildId)}`),
    apiItems(`/rule-violations?childId=${encodeURIComponent(APP.activeChildId)}`),
    apiItems(`/children/${APP.activeChildId}/goals`),
  ]);
  const childRules = rules.filter(rule => rule.targetRole === 'CHILD');
  const parentRules = rules.filter(rule => rule.targetRole === 'PARENT');
  const pending = violations.filter(v => v.targetRole === 'PARENT' && v.status === 'PENDING');
  screen.innerHTML = `${pageHeader('Семейные правила', 'Последствия заранее видны ребёнку; произвольных штрафов нет.', '<button class="btn btn-primary" data-create-rule>＋ Создать правило</button>')}
    <div class="grid grid-4" style="margin-bottom:18px"><div class="stat-card"><div class="stat-label">Для ребёнка</div><div class="stat-value">${childRules.length}</div></div><div class="stat-card"><div class="stat-label">Для взрослого</div><div class="stat-value">${parentRules.length}</div></div><div class="stat-card"><div class="stat-label">Ожидают решения</div><div class="stat-value">${pending.length}</div></div><div class="stat-card"><div class="stat-label">История</div><div class="stat-value">${violations.length}</div></div></div>
    ${pending.length ? `<section><h2>Ожидают решения</h2><div class="grid grid-2">${pending.map(v => `<article class="card"><div class="card-head"><div class="card-icon">⚖️</div><div style="flex:1"><h3 class="card-title">${escapeHtml(v.ruleSnapshot.title)}</h3><div class="card-subtitle">${formatDate(v.occurredAt,true)}</div></div>${statusChip(v.status)}</div><p>${escapeHtml(v.description)}</p><div class="meta-row"><span class="reward">Возможное начисление +${v.possibleXp} XP</span></div><div class="card-actions"><button class="btn btn-danger" data-reject-violation="${v.id}">Отклонить</button><button class="btn btn-success" data-approve-violation="${v.id}">Подтвердить</button></div></article>`).join('')}</div></section>` : ''}
    <section style="margin-top:20px"><h2>Правила для ребёнка</h2>${childRules.length ? `<div class="grid grid-2">${childRules.map(rule => ruleCard(rule, true)).join('')}</div>` : emptyState('📜','Правил пока нет','Создайте правило с заранее понятными последствиями.')}</section>
    <section style="margin-top:20px"><h2>Правила для взрослого</h2>${parentRules.length ? `<div class="grid grid-2">${parentRules.map(rule => ruleCard(rule, false)).join('')}</div>` : emptyState('🤝','Правил пока нет','Ребёнок сможет сообщить о нарушении и получить настроенную компенсацию XP.')}</section>
    <section style="margin-top:20px"><h2>История применений</h2>${violations.length ? `<div class="table-wrap panel"><table class="table"><thead><tr><th>Дата</th><th>Правило</th><th>Статус</th><th>Последствия</th><th></th></tr></thead><tbody>${violations.map(v=>`<tr><td>${formatDate(v.createdAt,true)}</td><td>${escapeHtml(v.ruleSnapshot?.title||'')}</td><td>${statusChip(v.status)}</td><td>${v.targetRole==='CHILD'?`${v.actualXpDelta??0} XP · ${v.actualStarsDelta??0} ⭐`:`+${v.actualXpDelta??v.possibleXp??0} XP`}</td><td>${v.status==='APPLIED'?`<button class="btn btn-small btn-ghost" data-reverse-violation="${v.id}">Отменить последствия</button>`:''}</td></tr>`).join('')}</tbody></table></div>` : emptyState('🧾','История пуста','Здесь появятся подтверждённые применения правил.')}</section>`;
  screen.querySelector('[data-create-rule]').addEventListener('click', () => openRuleForm(goals));
  screen.querySelectorAll('[data-apply-rule]').forEach(button => button.addEventListener('click', () => openApplyRule(rules.find(r=>r.id===button.dataset.applyRule))));
  screen.querySelectorAll('[data-pause-rule]').forEach(button => button.addEventListener('click', async()=>{await api(`/rules/${button.dataset.pauseRule}/pause`,{method:'POST'});toast('Статус правила изменён.');renderCurrentScreen();}));
  screen.querySelectorAll('[data-approve-violation]').forEach(button=>button.addEventListener('click',async()=>{const comment=prompt('Комментарий (необязательно):','')??'';await api(`/rule-violations/${button.dataset.approveViolation}/approve`,{method:'POST',body:{comment},idempotent:true});toast('Запрос подтверждён.');await loadBootstrap();renderCurrentScreen();updateTopbar();}));
  screen.querySelectorAll('[data-reject-violation]').forEach(button=>button.addEventListener('click',async()=>{const reason=prompt('Причина отклонения:');if(!reason)return;await api(`/rule-violations/${button.dataset.rejectViolation}/reject`,{method:'POST',body:{reason},idempotent:true});toast('Запрос отклонён.');renderCurrentScreen();}));
  screen.querySelectorAll('[data-reverse-violation]').forEach(button=>button.addEventListener('click',async()=>{const reason=prompt('Причина отмены последствий:');if(!reason)return;await api(`/rule-violations/${button.dataset.reverseViolation}/reverse`,{method:'POST',body:{reason},idempotent:true});toast('Прогресс и баланс восстановлены.');await loadBootstrap();renderCurrentScreen();updateTopbar();}));
};

function ruleCard(rule, childRule) {
  const effects = childRule
    ? [`${rule.xpPenalty ? `−${rule.xpPenalty} XP` : ''}`, `${rule.starsPenalty ? `−${rule.starsPenalty} ⭐` : ''}`, rule.resetStreak ? 'сброс серии' : '', rule.resetScope !== 'NONE' ? `сброс: ${rule.resetScope}` : ''].filter(Boolean).join(' · ')
    : `+${rule.xpCompensation} XP ребёнку`;
  return `<article class="card"><div class="card-head"><div class="card-icon">${childRule?'📏':'🤝'}</div><div style="flex:1"><h3 class="card-title">${escapeHtml(rule.title)}</h3><div class="card-subtitle">${escapeHtml(rule.description)}</div></div>${statusChip(rule.status)}</div><div class="panel panel-pad" style="margin-top:13px"><strong>Последствия</strong><p>${escapeHtml(effects)}</p></div><div class="meta-row"><span>${rule.applicationsLast30Days} применений за 30 дней</span></div><div class="card-actions">${childRule&&rule.status==='ACTIVE'?`<button class="btn btn-danger" data-apply-rule="${rule.id}">Зафиксировать нарушение</button>`:''}<button class="btn btn-ghost" data-pause-rule="${rule.id}">${rule.status==='ACTIVE'?'Приостановить':'Возобновить'}</button></div></article>`;
}

function openRuleForm(goals) {
  openDialog({title:'Новое семейное правило',wide:true,body:`<form class="form" id="rule-form"><div class="form-grid"><div class="field"><label>Для кого</label><select class="select" name="targetRole" id="rule-target"><option value="CHILD">Для ребёнка</option><option value="PARENT">Для взрослого</option></select></div><div class="field"><label>Название</label><input class="input" name="title" maxlength="100" required></div></div><div class="field"><label>Описание правила</label><textarea class="textarea" name="description" maxlength="1000" required></textarea></div><div class="field"><label>Как понять, что правило нарушено</label><textarea class="textarea" name="criterion" maxlength="500" required></textarea></div><div class="field"><label>Примеры</label><textarea class="textarea" name="examples" maxlength="1000"></textarea></div><div class="form-grid"><div class="field"><label>Активно с</label><input class="input" type="date" name="activeFrom" value="${todayIso()}" required></div><div class="field"><label>Активно до</label><input class="input" type="date" name="activeUntil"></div></div><div class="child-rule-fields"><h3>Последствия для ребёнка</h3><div class="form-grid-3"><div class="field"><label>Штраф XP</label><input class="input" type="number" name="xpPenalty" min="0" max="500" value="0"></div><div class="field"><label>Штраф звёзд</label><input class="input" type="number" name="starsPenalty" min="0" max="100" value="0"></div><div class="field"><label>Сброс прогресса</label><select class="select" name="resetScope" id="reset-scope"><option value="NONE">Нет</option><option value="CURRENT_STEP">Текущая ступень</option><option value="SELECTED_GOAL">Выбранная цель</option><option value="SELECTED_SKILL">Выбранный скилл</option><option value="ALL_SKILLS">Все скиллы</option></select></div></div><div class="field target-goal hidden"><label>Цель</label><select class="select" name="targetGoalId">${goals.map(g=>`<option value="${g.id}">${escapeHtml(g.name)}</option>`).join('')}</select></div><div class="field target-skill hidden"><label>Скилл</label><select class="select" name="targetSkillKey">${Object.entries(SKILL_ICONS).map(([k,i])=>`<option value="${k}">${i} ${k}</option>`).join('')}</select></div><div class="meta-row"><label class="checkbox"><input type="checkbox" name="resetStreak"><span>Сбросить серию дней</span></label><label class="checkbox"><input type="checkbox" name="requiresEvidence"><span>Требовать доказательство взрослого</span></label></div></div><div class="parent-rule-fields hidden"><h3>Компенсация ребёнку</h3><div class="field"><label>XP за подтверждение</label><input class="input" type="number" name="xpCompensation" min="1" max="500" value="15"></div><div class="meta-row"><label class="checkbox"><input type="checkbox" name="allowChildComment" checked><span>Разрешить комментарий</span></label><label class="checkbox"><input type="checkbox" name="allowFiles" checked><span>Разрешить файлы</span></label></div></div><button class="btn btn-primary" type="submit">Создать правило</button></form>`,onOpen(wrapper,close){
    const form=wrapper.querySelector('form');const target=form.querySelector('#rule-target');const scope=form.querySelector('#reset-scope');
    const update=()=>{const isChild=target.value==='CHILD';wrapper.querySelector('.child-rule-fields').classList.toggle('hidden',!isChild);wrapper.querySelector('.parent-rule-fields').classList.toggle('hidden',isChild);wrapper.querySelector('.target-goal').classList.toggle('hidden',!['CURRENT_STEP','SELECTED_GOAL'].includes(scope.value));wrapper.querySelector('.target-skill').classList.toggle('hidden',scope.value!=='SELECTED_SKILL');};target.addEventListener('change',update);scope.addEventListener('change',update);update();
    form.addEventListener('submit',async event=>{event.preventDefault();const v=formValues(form);const body={childProfileId:APP.activeChildId,targetRole:v.targetRole,title:v.title,description:v.description,criterion:v.criterion,examples:v.examples,activeFrom:v.activeFrom,activeUntil:v.activeUntil||undefined,status:'ACTIVE',xpPenalty:Number(v.xpPenalty||0),starsPenalty:Number(v.starsPenalty||0),resetStreak:v.resetStreak,resetScope:v.resetScope,targetGoalId:v.targetGoalId||undefined,targetSkillKey:v.targetSkillKey||undefined,requiresEvidence:v.requiresEvidence,xpCompensation:Number(v.xpCompensation||15),allowChildComment:v.allowChildComment,allowFiles:v.allowFiles};try{await api('/rules',{method:'POST',body,idempotent:true});close();toast('Правило создано.');renderCurrentScreen();}catch(error){showFormErrors(form,error);}});
  }});
}

function openApplyRule(rule) {
  const progress=APP.bootstrap.progress;const requiresTitle=['SELECTED_GOAL','SELECTED_SKILL','ALL_SKILLS'].includes(rule.resetScope);
  openDialog({title:'Применить семейное правило',body:`<form class="form" id="apply-rule-form"><div class="panel panel-pad"><strong>${escapeHtml(rule.title)}</strong><p>${escapeHtml(rule.description)}</p><div class="meta-row"><span>XP: ${progress.xp} → ${Math.max(0,progress.xp-rule.xpPenalty)}</span><span>⭐: ${progress.stars} → ${Math.max(0,progress.stars-rule.starsPenalty)}</span></div></div><div class="field"><label>Дата и время</label><input class="input" type="datetime-local" name="occurredAt" value="${localDateTimeInput()}" required></div><div class="field"><label>Комментарий</label><textarea class="textarea" name="comment" maxlength="1000" required></textarea></div><div class="field file-drop"><label>Файлы</label><input type="file" name="files" multiple><div class="upload-progress"><span data-progress></span></div></div>${requiresTitle?`<div class="field"><label>Для подтверждения введите название правила</label><input class="input" name="confirmTitle" required></div>`:''}<label class="checkbox"><input type="checkbox" name="confirmation" required><span>Я понимаю последствия и подтверждаю применение правила</span></label><button class="btn btn-danger" type="submit">Применить правило</button></form>`,onOpen(wrapper,close){
    const form=wrapper.querySelector('form');form.addEventListener('submit',async event=>{event.preventDefault();const v=formValues(form);const submit=form.querySelector('[type="submit"]');submit.disabled=true;try{const fileIds=[];for(const file of form.elements.files.files){fileIds.push((await uploadFile(file,'RULE_VIOLATION_EVIDENCE',wrapper.querySelector('[data-progress]'))).id);}await api(`/rules/${rule.id}/child-violations`,{method:'POST',body:{occurredAt:new Date(v.occurredAt).toISOString(),comment:v.comment,fileIds,confirmation:v.confirmation,confirmTitle:v.confirmTitle},idempotent:true});close();toast('Правило применено.');await loadBootstrap();renderCurrentScreen();updateTopbar();}catch(error){showFormErrors(form,error);}finally{submit.disabled=false;}});
  }});
}

SCREENS['PARENT:rewards'] = async function renderParentRewards(screen) {
  APP.rewardsTab ||= 'items';
  const [items, artifacts, orders] = await Promise.all([
    api(`/store/items?childId=${encodeURIComponent(APP.activeChildId)}&includeHidden=true&includeArchived=true`),
    api(`/artifacts?childId=${encodeURIComponent(APP.activeChildId)}&includeHidden=true&includeArchived=true`),
    apiItems(`/store/orders?childId=${encodeURIComponent(APP.activeChildId)}`),
  ]);
  const tabs = `<div class="segmented" style="max-width:620px;margin-bottom:18px"><button class="${APP.rewardsTab==='items'?'active':''}" data-reward-tab="items">Реальные награды</button><button class="${APP.rewardsTab==='artifacts'?'active':''}" data-reward-tab="artifacts">Артефакты</button><button class="${APP.rewardsTab==='orders'?'active':''}" data-reward-tab="orders">Заказы</button></div>`;
  let content=''; let action='';
  if(APP.rewardsTab==='items'){
    action='<button class="btn btn-primary" data-create-store-item>＋ Создать награду</button>';
    content=items.length?`<div class="grid grid-3">${items.map(item=>`<article class="card"><img class="store-card-image" src="${attr(item.image.displayUrl)}" alt="${attr(item.title)}"><div class="card-head" style="margin-top:12px"><div style="flex:1"><h3 class="card-title">${escapeHtml(item.title)}</h3><div class="card-subtitle">${escapeHtml(item.description)}</div></div>${item.archivedAt?statusChip('ARCHIVED'):item.isVisible?statusChip('ACTIVE'):'<span class="status">Скрыто</span>'}</div><div class="meta-row" style="margin-top:12px"><span class="reward star">${item.priceStars} ⭐</span><span>${item.stockMode==='UNLIMITED'?'без ограничения':`остаток ${item.stockQuantity}`}</span></div><div class="card-actions"><button class="btn btn-ghost" data-edit-store-item="${item.id}">Редактировать</button>${item.archivedAt?`<button class="btn btn-primary" data-restore-store-item="${item.id}">Восстановить</button>`:`<button class="btn btn-danger" data-archive-store-item="${item.id}">В архив</button>`}</div></article>`).join('')}</div>`:emptyState('🎁','Наград пока нет','Создайте семейную награду, которую ребёнок сможет купить за звёзды.');
  } else if(APP.rewardsTab==='artifacts'){
    action='<button class="btn btn-primary" data-create-artifact>＋ Создать артефакт</button>';
    content=artifacts.length?`<div class="grid grid-3">${artifacts.map(item=>`<article class="card"><img class="store-card-image" src="${attr(item.image.displayUrl)}" alt="${attr(item.title)}"><div class="card-head" style="margin-top:12px"><div style="flex:1"><h3 class="card-title">${escapeHtml(item.title)}</h3><div class="card-subtitle">${escapeHtml(SLOT_LABELS[item.slot])} · ${escapeHtml(STATUS_LABELS[item.rarity])}</div></div>${item.archivedAt?statusChip('ARCHIVED'):statusChip('ACTIVE')}</div><div class="meta-row" style="margin-top:12px"><span class="reward star">${item.priceStars} ⭐</span><span>уровень ${item.requiredLevel}+</span></div><div class="card-actions"><button class="btn btn-ghost" data-edit-artifact="${item.id}">Редактировать</button>${item.archivedAt?`<button class="btn btn-primary" data-restore-artifact="${item.id}">Восстановить</button>`:`<button class="btn btn-danger" data-archive-artifact="${item.id}">В архив</button>`}</div></article>`).join('')}</div>`:emptyState('✨','Артефактов пока нет','Создайте первый цифровой предмет для персонажа.');
  } else {
    content=orders.length?`<div class="table-wrap panel"><table class="table"><thead><tr><th>Награда</th><th>Цена</th><th>Дата</th><th>Статус</th><th>Действия</th></tr></thead><tbody>${orders.map(order=>`<tr><td><strong>${escapeHtml(order.itemSnapshot.title)}</strong></td><td>${order.priceStars} ⭐</td><td>${formatDate(order.createdAt,true)}</td><td>${statusChip(order.status)}</td><td>${order.status==='REQUESTED'?`<div class="card-actions"><button class="btn btn-small btn-danger" data-cancel-order="${order.id}">Отменить</button><button class="btn btn-small btn-success" data-fulfill-order="${order.id}">Выдано</button></div>`:''}</td></tr>`).join('')}</tbody></table></div>`:emptyState('📦','Заказов пока нет','Покупки ребёнка появятся здесь.');
  }
  screen.innerHTML=`${pageHeader('Награды', 'Реальные товары, цифровые артефакты и выдача заказов.', action)}${tabs}${content}`;
  screen.querySelectorAll('[data-reward-tab]').forEach(b=>b.addEventListener('click',()=>{APP.rewardsTab=b.dataset.rewardTab;renderCurrentScreen();}));
  screen.querySelector('[data-create-store-item]')?.addEventListener('click',()=>openStoreItemForm());
  screen.querySelector('[data-create-artifact]')?.addEventListener('click',()=>openArtifactForm());
  screen.querySelectorAll('[data-edit-store-item]').forEach(b=>b.addEventListener('click',()=>openStoreItemForm(items.find(i=>i.id===b.dataset.editStoreItem))));
  screen.querySelectorAll('[data-edit-artifact]').forEach(b=>b.addEventListener('click',()=>openArtifactForm(artifacts.find(i=>i.id===b.dataset.editArtifact))));
  screen.querySelectorAll('[data-archive-store-item]').forEach(b=>b.addEventListener('click',async()=>{if(!await confirmDialog('Архивировать награду','Существующие заказы сохранятся.','Архивировать',true))return;await api(`/store/items/${b.dataset.archiveStoreItem}/archive`,{method:'POST',body:{},idempotent:true});renderCurrentScreen();}));
  screen.querySelectorAll('[data-restore-store-item]').forEach(b=>b.addEventListener('click',async()=>{await api(`/store/items/${b.dataset.restoreStoreItem}/restore`,{method:'POST',body:{isVisible:true},idempotent:true});renderCurrentScreen();}));
  screen.querySelectorAll('[data-archive-artifact]').forEach(b=>b.addEventListener('click',async()=>{await api(`/artifacts/${b.dataset.archiveArtifact}/archive`,{method:'POST',idempotent:true});renderCurrentScreen();}));
  screen.querySelectorAll('[data-restore-artifact]').forEach(b=>b.addEventListener('click',async()=>{await api(`/artifacts/${b.dataset.restoreArtifact}/restore`,{method:'POST',idempotent:true});renderCurrentScreen();}));
  screen.querySelectorAll('[data-fulfill-order]').forEach(b=>b.addEventListener('click',async()=>{const comment=prompt('Комментарий к выдаче (необязательно):','')??'';await api(`/store/orders/${b.dataset.fulfillOrder}/fulfill`,{method:'POST',body:{comment},idempotent:true});toast('Заказ отмечен как выданный.');renderCurrentScreen();}));
  screen.querySelectorAll('[data-cancel-order]').forEach(b=>b.addEventListener('click',async()=>{const reason=prompt('Причина отмены (необязательно):','')??'';await api(`/store/orders/${b.dataset.cancelOrder}/cancel`,{method:'POST',body:{reason},idempotent:true});toast('Заказ отменён, звёзды возвращены.');renderCurrentScreen();}));
};

function openStoreItemForm(item=null){
  openDialog({title:item?'Редактировать награду':'Новая реальная награда',body:`<form class="form" id="store-item-form"><div class="field"><label>Название</label><input class="input" name="title" value="${attr(item?.title||'')}" maxlength="80" required></div><div class="field"><label>Описание</label><textarea class="textarea" name="description" maxlength="500">${escapeHtml(item?.description||'')}</textarea></div><div class="form-grid"><div class="field"><label>Цена, звёзды</label><input class="input" type="number" name="priceStars" value="${item?.priceStars||10}" min="1" max="9999" required></div><div class="field"><label>Остаток</label><select class="select" name="stockMode" id="stock-mode"><option value="LIMITED" ${item?.stockMode!=='UNLIMITED'?'selected':''}>Ограничен</option><option value="UNLIMITED" ${item?.stockMode==='UNLIMITED'?'selected':''}>Без ограничения</option></select></div></div><div class="field stock-field"><label>Количество</label><input class="input" type="number" name="stockQuantity" value="${item?.stockQuantity??3}" min="0" max="99"></div><div class="field file-drop"><label>Изображение</label>${item?`<img class="preview-image" src="${attr(item.image.thumbnailUrl)}" alt="">`:''}<input type="file" name="imageFile" accept="image/jpeg,image/png,image/webp,image/heic"><div class="upload-progress"><span data-progress></span></div><label class="checkbox"><input type="checkbox" name="removeImage"><span>Удалить изображение и вернуть placeholder</span></label></div><div class="form-grid"><label class="checkbox"><input type="checkbox" name="isVisible" ${item?.isVisible!==false?'checked':''}><span>Показывать на витрине</span></label><div class="field"><label>Порядок</label><input class="input" type="number" name="sortOrder" value="${item?.sortOrder??100}" min="0" max="999"></div></div><button class="btn btn-primary" type="submit">Сохранить</button></form>`,onOpen(wrapper,close){
    const form=wrapper.querySelector('form');const stock=form.querySelector('#stock-mode');const update=()=>wrapper.querySelector('.stock-field').classList.toggle('hidden',stock.value==='UNLIMITED');stock.addEventListener('change',update);update();form.addEventListener('submit',async event=>{event.preventDefault();const v=formValues(form);const submit=form.querySelector('[type="submit"]');submit.disabled=true;try{let imageFileId;const file=form.elements.imageFile.files[0];if(file)imageFileId=(await uploadFile(file,'GRAPHIC_ASSET',wrapper.querySelector('[data-progress]'))).id;const body={title:v.title,description:v.description,priceStars:Number(v.priceStars),stockMode:v.stockMode,stockQuantity:v.stockMode==='LIMITED'?Number(v.stockQuantity):undefined,imageFileId,removeImage:v.removeImage,isVisible:v.isVisible,sortOrder:Number(v.sortOrder),expectedRevision:item?.revision};if(item)await api(`/store/items/${item.id}`,{method:'PATCH',body});else await api('/store/items',{method:'POST',body,idempotent:true});close();toast('Награда сохранена.');renderCurrentScreen();}catch(error){showFormErrors(form,error);}finally{submit.disabled=false;}});
  }});
}

function openArtifactForm(item=null){
  openDialog({title:item?'Редактировать артефакт':'Новый артефакт',body:`<form class="form" id="artifact-form"><div class="field"><label>Название</label><input class="input" name="title" value="${attr(item?.title||'')}" maxlength="80" required></div><div class="field"><label>Описание</label><textarea class="textarea" name="description" maxlength="500">${escapeHtml(item?.description||'')}</textarea></div><div class="form-grid"><div class="field"><label>Слот</label><select class="select" name="slot">${Object.entries(SLOT_LABELS).map(([key,label])=>`<option value="${key}" ${item?.slot===key?'selected':''}>${label}</option>`).join('')}</select></div><div class="field"><label>Редкость</label><select class="select" name="rarity">${['COMMON','RARE','EPIC','LEGENDARY'].map(r=>`<option value="${r}" ${item?.rarity===r?'selected':''}>${STATUS_LABELS[r]}</option>`).join('')}</select></div></div><div class="form-grid"><div class="field"><label>Цена, звёзды</label><input class="input" type="number" name="priceStars" value="${item?.priceStars||8}" min="1" max="9999"></div><div class="field"><label>Минимальный уровень</label><input class="input" type="number" name="requiredLevel" value="${item?.requiredLevel||1}" min="1" max="10"></div></div><div class="field file-drop"><label>Изображение</label>${item?`<img class="preview-image" src="${attr(item.image.thumbnailUrl)}" alt="">`:''}<input type="file" name="imageFile" accept="image/jpeg,image/png,image/webp,image/heic"><div class="upload-progress"><span data-progress></span></div><label class="checkbox"><input type="checkbox" name="removeImage"><span>Удалить изображение</span></label></div><div class="form-grid"><label class="checkbox"><input type="checkbox" name="isVisible" ${item?.isVisible!==false?'checked':''}><span>Показывать в магазине</span></label><div class="field"><label>Порядок</label><input class="input" type="number" name="sortOrder" value="${item?.sortOrder??100}" min="0" max="999"></div></div><button class="btn btn-primary" type="submit">Сохранить</button></form>`,onOpen(wrapper,close){
    const form=wrapper.querySelector('form');form.addEventListener('submit',async event=>{event.preventDefault();const v=formValues(form);const submit=form.querySelector('[type="submit"]');submit.disabled=true;try{let imageFileId;const file=form.elements.imageFile.files[0];if(file)imageFileId=(await uploadFile(file,'GRAPHIC_ASSET',wrapper.querySelector('[data-progress]'))).id;const body={title:v.title,description:v.description,slot:v.slot,rarity:v.rarity,priceStars:Number(v.priceStars),requiredLevel:Number(v.requiredLevel),imageFileId,removeImage:v.removeImage,isVisible:v.isVisible,sortOrder:Number(v.sortOrder),expectedRevision:item?.revision};if(item)await api(`/artifacts/${item.id}`,{method:'PATCH',body});else await api('/artifacts',{method:'POST',body,idempotent:true});close();toast('Артефакт сохранён.');renderCurrentScreen();}catch(error){showFormErrors(form,error);}finally{submit.disabled=false;}});
  }});
}

async function renderChatScreen(screen) {
  const conversations = await api('/conversations');
  let conversation = APP.session.role === 'PARENT'
    ? conversations.find(c => c.childProfileId === APP.activeChildId) || conversations[0]
    : conversations[0];
  if (!conversation) {
    screen.innerHTML = `${pageHeader('Чат','Диалог взрослого и ребёнка.')}${emptyState('💬','Чат ещё не создан','Он появится вместе с профилем ребёнка.')}`;
    return;
  }
  APP.currentChatConversationId = conversation.id;
  const page = await api(`/conversations/${conversation.id}/messages?limit=50`);
  const myRole = APP.session.role;
  APP.chatLastMessageId=page.items.at(-1)?.id||'';
  screen.innerHTML = `${pageHeader('Чат', `Диалог: ${conversation.title}${page.unread?` · непрочитанных: ${page.unread}`:''}`)}<section class="panel chat-layout"><button class="btn btn-ghost ${page.nextBefore?'':'hidden'}" data-load-older>Загрузить предыдущие сообщения</button><div class="chat-messages" id="chat-messages">${page.items.length ? chatMessagesHtml(page.items,myRole,page.items) : emptyState('💬','Начните диалог','Сообщения синхронизируются без перезагрузки.')}</div><div class="card-subtitle hidden" data-reply-banner></div><form class="chat-compose" id="chat-form"><input type="hidden" name="replyToMessageId"><label class="btn btn-ghost btn-icon" title="Приложить файл">📎<input class="sr-only" type="file" name="files" multiple></label><textarea class="textarea" name="text" maxlength="2000" placeholder="Сообщение…" aria-label="Сообщение"></textarea><button class="btn btn-primary btn-icon" type="submit" aria-label="Отправить">➤</button></form></section>`;
  const container=screen.querySelector('#chat-messages');let nextBefore=page.nextBefore;let knownMessages=[...page.items];container.scrollTop=container.scrollHeight;
  const bindMessageActions=(root=screen)=>{
    root.querySelectorAll('[data-reply-message]:not([data-bound])').forEach(button=>{button.dataset.bound='1';button.addEventListener('click',()=>{const message=knownMessages.find(item=>item.id===button.dataset.replyMessage);const form=screen.querySelector('#chat-form');form.elements.replyToMessageId.value=message.id;const banner=screen.querySelector('[data-reply-banner]');banner.textContent=`Ответ на: ${(message.text||'файл').slice(0,100)} · нажмите, чтобы отменить`;banner.classList.remove('hidden');banner.onclick=()=>{form.elements.replyToMessageId.value='';banner.classList.add('hidden');};form.elements.text.focus();});});
    root.querySelectorAll('[data-delete-message]:not([data-bound])').forEach(button=>{button.dataset.bound='1';button.addEventListener('click',async()=>{if(!await confirmDialog('Удалить сообщение','Удаление доступно в течение 15 минут.','Удалить',true))return;try{const updated=await api(`/messages/${button.dataset.deleteMessage}`,{method:'DELETE'});const card=button.closest('.message');card.outerHTML=chatMessageHtml(updated,myRole,knownMessages);bindMessageActions(screen);}catch(error){toast(error.message,'error');}});});
    root.querySelectorAll('[data-hide-message]:not([data-bound])').forEach(button=>{button.dataset.bound='1';button.addEventListener('click',async()=>{const reason=prompt('Причина скрытия сообщения:');if(!reason)return;const updated=await api(`/messages/${button.dataset.hideMessage}/hide`,{method:'POST',body:{reason}});button.closest('.message').outerHTML=chatMessageHtml(updated,myRole,knownMessages);bindMessageActions(screen);toast('Сообщение скрыто от ребёнка.');});});
  };
  bindMessageActions();
  screen.querySelector('[data-load-older]').addEventListener('click',async event=>{if(!nextBefore)return;const older=await api(`/conversations/${conversation.id}/messages?limit=50&before=${encodeURIComponent(nextBefore)}`);const oldHeight=container.scrollHeight;knownMessages=[...older.items,...knownMessages];container.insertAdjacentHTML('afterbegin',chatMessagesHtml(older.items,myRole,knownMessages));nextBefore=older.nextBefore;event.currentTarget.classList.toggle('hidden',!nextBefore);container.scrollTop=container.scrollHeight-oldHeight;bindMessageActions();});
  if(page.items.length){await api(`/conversations/${conversation.id}/read`,{method:'POST',body:{lastReadMessageId:page.items.at(-1).id}}).catch(()=>{});}
  screen.querySelector('#chat-form').addEventListener('submit',async event=>{event.preventDefault();const form=event.currentTarget;const text=form.elements.text.value;const files=Array.from(form.elements.files.files);const replyToMessageId=form.elements.replyToMessageId.value||null;if(!text.trim()&&!files.length)return;const optimisticId=`optimistic-${uuid()}`;const optimistic={id:optimisticId,authorRole:myRole,text,fileIds:[],files:[],replyToMessageId,deliveryStatus:'SENT',createdAt:new Date().toISOString()};container.insertAdjacentHTML('beforeend',chatMessagesHtml([optimistic],myRole,knownMessages,knownMessages.at(-1)?.createdAt?.slice(0,10)||'',true));container.scrollTop=container.scrollHeight;form.querySelector('[type="submit"]').disabled=true;try{const fileIds=[];for(const file of files)fileIds.push((await uploadFile(file,'CHAT_ATTACHMENT')).id);const message=await api(`/conversations/${conversation.id}/messages`,{method:'POST',body:{text,fileIds,replyToMessageId,clientMessageId:uuid()},idempotent:true});container.querySelector(`[data-message-id="${optimisticId}"]`)?.remove();const previousDate=knownMessages.at(-1)?.createdAt?.slice(0,10)||'';knownMessages.push(message);APP.chatLastMessageId=message.id;container.insertAdjacentHTML('beforeend',chatMessagesHtml([message],myRole,knownMessages,previousDate));form.reset();screen.querySelector('[data-reply-banner]').classList.add('hidden');bindMessageActions();container.scrollTop=container.scrollHeight;}catch(error){container.querySelector(`[data-message-id="${optimisticId}"]`)?.classList.add('error');toast(error.message,'error');}finally{form.querySelector('[type="submit"]').disabled=false;}});
}
function chatMessagesHtml(items,myRole,context=items,previousDate='',optimistic=false){
  let lastDate=previousDate;
  return items.map(message=>{const currentDate=String(message.createdAt||'').slice(0,10);const separator=currentDate&&currentDate!==lastDate?`<div class="message-date" role="separator">${formatDate(currentDate)}</div>`:'';lastDate=currentDate;return `${separator}${chatMessageHtml(message,myRole,context,optimistic)}`;}).join('');
}
function chatMessageHtml(message,myRole,messages=[],optimistic=false){
  const own=message.authorRole===myRole;const files=(message.files||[]).map(file=>file.mime?.startsWith('image/')?`<a href="${attr(file.contentUrl)}" target="_blank"><img src="${attr(file.thumbnailUrl||file.contentUrl)}" alt="${attr(file.originalName)}"></a>`:`<a class="btn btn-small btn-ghost" href="${attr(file.contentUrl)}" target="_blank">📎 ${escapeHtml(file.originalName)}</a>`).join('');
  const replied=messages.find(item=>item.id===message.replyToMessageId);const actions=optimistic||message.deletedAt?'':`<div class="card-actions"><button class="btn btn-small btn-ghost" data-reply-message="${attr(message.id)}">Ответить</button>${own?`<button class="btn btn-small btn-ghost" data-delete-message="${attr(message.id)}">Удалить</button>`:''}${myRole==='PARENT'&&!own&&!message.hiddenAt?`<button class="btn btn-small btn-ghost" data-hide-message="${attr(message.id)}">Скрыть</button>`:''}</div>`;
  const delivery={SENT:'отправлено',DELIVERED:'доставлено',READ:'прочитано'}[message.deliveryStatus]||'отправлено';
  return `<article class="message ${own?'own':''}" data-message-id="${attr(message.id)}"><div class="message-meta">${own?'Вы':message.authorRole==='PARENT'?'Взрослый':'Ребёнок'} · ${formatDate(message.createdAt,true)}${optimistic?' · отправляется…':own?` · ${delivery}`:''}${message.hiddenAt?' · скрыто':''}</div>${replied?`<div class="card-subtitle">↪ ${escapeHtml((replied.text||'Файл').slice(0,120))}</div>`:''}<div class="message-text">${escapeHtml(message.text||'')}</div>${files?`<div class="message-files">${files}</div>`:''}${actions}</article>`;
}
SCREENS['PARENT:chat']=renderChatScreen;
SCREENS['CHILD:chat']=renderChatScreen;

SCREENS['PARENT:progress']=async function renderParentProgress(screen){
  APP.progressDays||=30;APP.progressSkill||='';const to=todayIso();const from=new Date();from.setDate(from.getDate()-(APP.progressDays-1));const fromIso=from.toISOString().slice(0,10);const skillQuery=APP.progressSkill?`&skill=${encodeURIComponent(APP.progressSkill)}`:'';const eventSkillQuery=APP.progressSkill?`&skillKey=${encodeURIComponent(APP.progressSkill)}`:'';
  const [data,events]=await Promise.all([api(`/children/${APP.activeChildId}/progress?dateFrom=${fromIso}&dateTo=${to}${skillQuery}`),apiItems(`/children/${APP.activeChildId}/events?dateFrom=${fromIso}&dateTo=${to}${eventSkillQuery}`)]);
  screen.innerHTML=`${pageHeader('Прогресс','Сводка выбранного ребёнка без сравнений и рейтингов.')}<section class="panel panel-pad"><div class="form-grid"><div class="field"><label>Период</label><select class="select" data-progress-days><option value="7">7 дней</option><option value="30">30 дней</option><option value="90">90 дней</option><option value="365">Год</option></select></div><div class="field"><label>Скилл</label><select class="select" data-progress-skill><option value="">Все скиллы</option>${data.skills.map(skill=>`<option value="${attr(skill.key)}">${skill.icon} ${escapeHtml(skill.shortName)}</option>`).join('')}</select></div></div></section><div class="grid grid-4" style="margin-top:18px"><div class="stat-card"><div class="stat-label">XP и уровень</div><div class="stat-value">${data.progress.xp}</div><div class="stat-sub">Уровень ${data.progress.level}</div>${progressBar(data.progress.percent,'Уровень персонажа')}</div><div class="stat-card"><div class="stat-label">Баланс звёзд</div><div class="stat-value">${data.progress.stars} ⭐</div><div class="stat-sub">Начислено за период: ${data.earned.stars}</div></div><div class="stat-card"><div class="stat-label">Серия дней</div><div class="stat-value">${data.streak.current} 🔥</div><div class="stat-sub">Максимум: ${data.streak.max}</div></div><div class="stat-card"><div class="stat-label">Завершённые цели</div><div class="stat-value">${data.completedGoals}</div><div class="stat-sub">Артефактов: ${data.ownedArtifacts}, надето: ${data.equippedArtifacts}</div></div></div><h2 style="margin-top:22px">Скиллы</h2><div class="grid grid-3">${data.skills.map(skill=>`<article class="card"><div class="card-head"><div class="card-icon">${skill.icon}</div><div><h3 class="card-title">${escapeHtml(skill.shortName)}</h3><div class="card-subtitle">Уровень ${skill.currentLevel} · ${skill.completedGoals} целей</div></div></div><div style="margin-top:12px">${progressBar(skill.currentLevel/5*100,skill.shortName)}</div></article>`).join('')}</div><h2 style="margin-top:22px">Задания за ${APP.progressDays} дней</h2><div class="grid grid-4">${['OPEN','SUBMITTED','APPROVED','RETURNED'].map(status=>`<div class="stat-card"><div class="stat-label">${STATUS_LABELS[status]}</div><div class="stat-value">${data.assignmentCounts[status]||0}</div></div>`).join('')}</div><h2 style="margin-top:22px">Журнал событий</h2>${events.length?`<div class="table-wrap panel"><table class="table"><thead><tr><th>Дата</th><th>Событие</th><th>Источник</th><th>Детали</th></tr></thead><tbody>${events.map(e=>`<tr><td>${formatDate(e.occurredAt,true)}</td><td>${escapeHtml(e.title)}</td><td>${escapeHtml(e.actorRole||'Система')}</td><td><code>${escapeHtml(JSON.stringify(e.payload))}</code></td></tr>`).join('')}</tbody></table></div>`:emptyState('📊','Журнал пуст','События появятся после действий в приложении.')}`;
  screen.querySelector('[data-progress-days]').value=String(APP.progressDays);screen.querySelector('[data-progress-skill]').value=APP.progressSkill;screen.querySelector('[data-progress-days]').addEventListener('change',event=>{APP.progressDays=Number(event.target.value);renderCurrentScreen();});screen.querySelector('[data-progress-skill]').addEventListener('change',event=>{APP.progressSkill=event.target.value;renderCurrentScreen();});
};

SCREENS['PARENT:more']=async function renderParentMore(screen){
  const [children,household,streakResult]=await Promise.all([api('/children?includeArchived=true'),api('/household'),APP.activeChildId?api(`/children/${APP.activeChildId}/streak`):Promise.resolve(null)]);const streak=streakResult||{settings:{enabled:false,minimumApprovedTasks:1,graceDaysPerMonth:0,visibleToChild:false}};
  screen.innerHTML=`${pageHeader('Ещё','Дети, устройства, семья и настройки.','<button class="btn btn-primary" data-add-child>＋ Добавить ребёнка</button>')}<div class="split"><section><h2>Дети и устройства</h2><div class="stack">${children.map(child=>`<article class="card"><div class="card-head"><div class="card-icon">🧒</div><div style="flex:1"><h3 class="card-title">${escapeHtml(child.displayName)}</h3><div class="card-subtitle">Логин: ${escapeHtml(child.login)} · ${child.xp} XP · ${child.stars} ⭐ · уровень ${child.level}</div></div>${statusChip(child.accountStatus||child.status)}</div><div class="meta-row" style="margin-top:12px"><span>${child.openAssignments} открытых заданий</span><span>${child.passwordConfigured?'Пароль настроен':'⚠️ Пароль ещё не установлен'}</span><span>Последняя активность: ${child.lastSeenAt?formatDate(child.lastSeenAt,true):'нет'}</span></div><div class="card-actions"><button class="btn btn-primary" data-child-active="${child.id}">Открыть</button><button class="btn btn-ghost" data-edit-child="${child.id}">Редактировать</button><button class="btn btn-ghost" data-password-link="${child.id}">Ссылка для пароля</button><button class="btn btn-ghost" data-devices="${child.id}">Устройства</button>${child.status==='ACTIVE'?`<button class="btn btn-danger" data-archive-child="${child.id}">Архивировать</button>`:`<button class="btn btn-success" data-restore-child="${child.id}">Восстановить</button>`}</div></article>`).join('')}</div></section><aside class="stack"><section class="panel panel-pad"><h2>Семья</h2><form class="form" id="household-form"><div class="field"><label>Название</label><input class="input" name="name" value="${attr(household.name)}"></div><div class="field"><label>Часовой пояс</label><input class="input" name="timezone" value="${attr(household.timezone)}"></div><button class="btn btn-primary" type="submit">Сохранить</button></form></section><section class="panel panel-pad"><h2>Серия дней</h2><form class="form" id="streak-form"><label class="checkbox"><input type="checkbox" name="enabled" ${streak.settings.enabled?'checked':''}><span>Серия включена</span></label><div class="field"><label>Минимум подтверждённых заданий</label><input class="input" type="number" name="minimumApprovedTasks" min="1" max="20" value="${streak.settings.minimumApprovedTasks}"></div><div class="field"><label>Льготные пропуски в месяц</label><input class="input" type="number" name="graceDaysPerMonth" min="0" max="3" value="${streak.settings.graceDaysPerMonth}"></div><label class="checkbox"><input type="checkbox" name="visibleToChild" ${streak.settings.visibleToChild?'checked':''}><span>Показывать ребёнку</span></label><button class="btn btn-primary" type="submit">Сохранить настройки серии</button></form></section><section class="panel panel-pad"><h2>Служебное</h2><div class="stack"><button class="btn btn-ghost" data-cleanup-files>Очистить временные файлы</button><button class="btn btn-danger" data-logout-more>Выйти</button></div></section></aside></div>`;
  screen.querySelector('[data-add-child]').addEventListener('click',openAddChild);
  if(!APP.activeChildId)screen.querySelector('#streak-form').innerHTML=emptyState('🧒','Нет активного профиля','Сначала восстановите профиль или создайте новый.');
  screen.querySelectorAll('[data-child-active]').forEach(b=>b.addEventListener('click',async()=>{APP.activeChildId=b.dataset.childActive;localStorage.setItem('nextStepActiveChild',APP.activeChildId);await loadBootstrap();toast('Активный ребёнок изменён.');renderShell();}));
  screen.querySelectorAll('[data-password-link]').forEach(b=>b.addEventListener('click',()=>openPasswordLink(b.dataset.passwordLink)));
  screen.querySelectorAll('[data-edit-child]').forEach(b=>b.addEventListener('click',()=>openEditChild(children.find(child=>child.id===b.dataset.editChild))));
  screen.querySelectorAll('[data-devices]').forEach(b=>b.addEventListener('click',()=>openDevices(b.dataset.devices)));
  screen.querySelectorAll('[data-archive-child]').forEach(b=>b.addEventListener('click',async()=>{if(!await confirmDialog('Архивировать профиль','Сессии ребёнка будут отозваны, новые задания закрыты.','Архивировать',true))return;try{await api(`/children/${b.dataset.archiveChild}/archive`,{method:'POST',body:{confirmation:true}});}catch(e){if(e.code!=='LAST_ACTIVE_CHILD')return toast(e.message,'error');if(!await confirmDialog('Последний активный профиль','После архивирования останутся только архивные профили. Продолжить?','Архивировать последний',true))return;await api(`/children/${b.dataset.archiveChild}/archive`,{method:'POST',body:{confirmation:true,confirmLastActive:true}});}toast('Профиль архивирован.');await loadSession();renderShell();}));
  screen.querySelectorAll('[data-restore-child]').forEach(b=>b.addEventListener('click',async()=>{await api(`/children/${b.dataset.restoreChild}/restore`,{method:'POST'});renderCurrentScreen();}));
  screen.querySelector('#household-form').addEventListener('submit',async e=>{e.preventDefault();const v=formValues(e.currentTarget);try{await api('/household',{method:'PATCH',body:{...v,expectedRevision:household.revision}});toast('Настройки семьи сохранены.');}catch(error){showFormErrors(e.currentTarget,error);}});
  screen.querySelector('#streak-form').addEventListener('submit',async e=>{e.preventDefault();const v=formValues(e.currentTarget);try{await api(`/children/${APP.activeChildId}/streak-settings`,{method:'PATCH',body:{enabled:v.enabled,minimumApprovedTasks:Number(v.minimumApprovedTasks),graceDaysPerMonth:Number(v.graceDaysPerMonth),visibleToChild:v.visibleToChild,weekdays:[0,1,2,3,4,5,6]}});toast('Настройки серии сохранены.');}catch(error){showFormErrors(e.currentTarget,error);}});
  screen.querySelector('[data-cleanup-files]').addEventListener('click',async()=>{const result=await api('/files/cleanup',{method:'POST'});toast(`Удалено файлов: ${result.removedCount}`);});
  screen.querySelector('[data-logout-more]').addEventListener('click',async()=>{await api('/auth/logout',{method:'POST'}).catch(()=>{});clearSession();});
};

function openEditChild(child){
  openDialog({title:'Редактировать профиль ребёнка',body:`<form class="form" id="edit-child-form"><div class="field"><label>Имя</label><input class="input" name="displayName" value="${attr(child.displayName)}" maxlength="60" required></div><div class="field"><label>Короткое имя</label><input class="input" name="shortName" value="${attr(child.shortName||'')}" maxlength="30"></div><div class="field"><label>Часовой пояс</label><input class="input" name="timezone" value="${attr(child.timezone)}" required></div><div class="field"><label>Лимит главных заданий</label><input class="input" type="number" name="dailyFocusLimit" value="${attr(child.dailyFocusLimit)}" min="1" max="10"></div><button class="btn btn-primary" type="submit">Сохранить</button></form>`,onOpen(wrapper,close){const form=wrapper.querySelector('#edit-child-form');form.addEventListener('submit',async event=>{event.preventDefault();const values=formValues(form);try{await api(`/children/${child.id}`,{method:'PATCH',body:{...values,dailyFocusLimit:Number(values.dailyFocusLimit),expectedRevision:child.revision}});close();toast('Профиль обновлён.');await loadSession();renderShell();}catch(error){showFormErrors(form,error);}});}});
}

function openAddChild(){
  openDialog({title:'Добавить ребёнка',body:`<form class="form" id="add-child-form"><div class="field"><label>Имя</label><input class="input" name="displayName" maxlength="60" required></div><div class="field"><label>Короткое имя</label><input class="input" name="shortName" maxlength="30"></div><div class="field"><label>Логин</label><input class="input" name="login" pattern="[A-Za-z0-9._-]{3,32}" required></div><div class="field"><label>Часовой пояс</label><input class="input" name="timezone" value="${attr(APP.bootstrap.household.timezone)}"></div><div class="field"><label>Лимит главных заданий</label><input class="input" type="number" name="dailyFocusLimit" value="3" min="1" max="10"></div><button class="btn btn-primary" type="submit">Создать учётную запись</button></form>`,onOpen(wrapper,close){wrapper.querySelector('form').addEventListener('submit',async e=>{e.preventDefault();const v=formValues(e.currentTarget);try{await api('/children',{method:'POST',body:{...v,dailyFocusLimit:Number(v.dailyFocusLimit)}});close();toast('Профиль создан. Теперь выпустите ссылку для пароля.');await loadSession();renderShell();}catch(error){showFormErrors(e.currentTarget,error);}});}});
}
async function openPasswordLink(childId){
  const link=await api(`/children/${childId}/password-links`,{method:'POST',body:{purpose:'PASSWORD_RESET'}});
  openDialog({title:'Одноразовая ссылка для пароля',body:`<div class="stack"><div class="panel panel-pad"><strong>${escapeHtml(link.child.displayName)}</strong><p>Логин: ${escapeHtml(link.child.login)}</p></div><img src="${attr(link.qrDataUrl)}" alt="QR-код" style="width:260px;max-width:100%;margin:auto;background:white;padding:12px;border-radius:16px"><div class="field"><label>Ссылка</label><input class="input" value="${attr(link.url)}" readonly></div><p class="card-subtitle">Действует до ${formatDate(link.expiresAt,true)} и только один раз.</p><button class="btn btn-primary" data-copy-link>Скопировать ссылку</button><button class="btn btn-danger" data-revoke-link>Отозвать ссылку</button></div>`,onOpen(wrapper,close){wrapper.querySelector('[data-copy-link]').addEventListener('click',async()=>{await navigator.clipboard.writeText(link.url);toast('Ссылка скопирована.');});wrapper.querySelector('[data-revoke-link]').addEventListener('click',async()=>{await api(`/children/${childId}/password-links`,{method:'DELETE'});close();toast('Ссылка отозвана.');});}});
}
async function openDevices(childId){
  const devices=await api(`/children/${childId}/devices`);
  openDialog({title:'Подключённые устройства',body:devices.length?`<div class="stack">${devices.map(d=>`<article class="card"><div class="card-head"><div class="card-icon">📱</div><div style="flex:1"><strong>${escapeHtml(d.device_name)}</strong><div class="card-subtitle">Последняя активность: ${formatDate(d.last_seen_at,true)}<br>До: ${formatDate(d.expires_at,true)}</div></div>${d.revoked_at?statusChip('ARCHIVED'):`<button class="btn btn-danger btn-small" data-revoke-device="${d.id}">Отозвать</button>`}</div></article>`).join('')}</div>`:emptyState('📱','Устройств нет','Ребёнок ещё не входил.'),onOpen(wrapper){wrapper.querySelectorAll('[data-revoke-device]').forEach(b=>b.addEventListener('click',async()=>{await api(`/children/${childId}/devices/${b.dataset.revokeDevice}`,{method:'DELETE'});b.closest('.card').remove();toast('Устройство отозвано.');}));}});
}

// --- Child application -----------------------------------------------------------

function familyTodayIso() {
  const timeZone = activeChild()?.timezone || APP.bootstrap?.household?.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const sourceDate = APP.bootstrap?.serverTime ? new Date(APP.bootstrap.serverTime) : new Date();
  try {
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(sourceDate).reduce((acc, part) => {
      if (part.type !== 'literal') acc[part.type] = part.value;
      return acc;
    }, {});
    return `${parts.year}-${parts.month}-${parts.day}`;
  } catch {
    return todayIso();
  }
}

function shiftIsoDate(value, days) {
  const dateValue = new Date(`${value}T12:00:00Z`);
  dateValue.setUTCDate(dateValue.getUTCDate() + days);
  return dateValue.toISOString().slice(0, 10);
}

function formatBytes(bytes) {
  const number = Number(bytes || 0);
  if (number < 1024) return `${number} Б`;
  if (number < 1024 * 1024) return `${Math.round(number / 1024)} КБ`;
  return `${(number / 1024 / 1024).toFixed(number >= 10 * 1024 * 1024 ? 0 : 1)} МБ`;
}

function assetImage(asset, className, fallbackUrl, altText, variant = 'display') {
  const selected = variant === 'thumbnail' ? asset?.thumbnailUrl : asset?.displayUrl;
  const url = selected || asset?.thumbnailUrl || fallbackUrl;
  const fallback = fallbackUrl || '/assets/image-placeholder.svg';
  if (url?.startsWith('/api/files/')) {
    return `<img class="${attr(className)}" data-protected-src="${attr(url)}" data-fallback-src="${attr(fallback)}" src="${attr(fallback)}" alt="${attr(altText || asset?.alt || '')}">`;
  }
  return `<img class="${attr(className)}" data-fallback-src="${attr(fallback)}" src="${attr(url || fallback)}" alt="${attr(altText || asset?.alt || '')}">`;
}

async function hydrateProtectedImages(root = document) {
  if (!root?.querySelectorAll) return;
  const images = Array.from(root.querySelectorAll('img[data-protected-src], img[src^="/api/files/"]'));
  await Promise.allSettled(images.map(async image => {
    if (image.dataset.assetLoaded === 'true' || image.dataset.assetLoading === 'true') return;
    const source = image.dataset.protectedSrc || image.getAttribute('src');
    if (!source?.startsWith('/api/files/')) return;
    image.dataset.protectedSrc = source;
    image.dataset.assetLoading = 'true';
    const fallback = image.dataset.fallbackSrc || '/assets/image-placeholder.svg';
    if (image.getAttribute('src')?.startsWith('/api/files/')) image.src = fallback;
    try {
      const headers = new Headers();
      if (APP.token) headers.set('Authorization', `Bearer ${APP.token}`);
      const response = await fetch(source, { headers });
      if (!response.ok) throw new Error(`Asset ${response.status}`);
      const blobUrl = URL.createObjectURL(await response.blob());
      if (image.dataset.objectUrl) URL.revokeObjectURL(image.dataset.objectUrl);
      image.dataset.objectUrl = blobUrl;
      image.src = blobUrl;
      image.dataset.assetLoaded = 'true';
    } catch (error) {
      console.warn('Не удалось загрузить защищённое изображение', error);
      image.src = fallback;
    } finally {
      delete image.dataset.assetLoading;
    }
  }));
}

async function openProtectedFile(url, filename = 'file', openInNewTab = true) {
  if (!url) return;
  const headers = new Headers();
  if (APP.token) headers.set('Authorization', `Bearer ${APP.token}`);
  const response = await fetch(url, { headers });
  if (!response.ok) {
    let payload = null;
    try { payload = await response.json(); } catch {}
    throw new ApiError(payload || { message: 'Не удалось открыть файл.' }, response.status);
  }
  const objectUrl = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = objectUrl;
  if (openInNewTab) {
    link.target = '_blank';
    link.rel = 'noopener';
  } else {
    link.download = filename;
  }
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
}

function bindGlobalHandlers() {
  if (APP.globalHandlersBound) return;
  APP.globalHandlersBound = true;
  document.addEventListener('click', async event => {
    const fileAction = event.target.closest('[data-secure-file-url]');
    if (!fileAction) return;
    event.preventDefault();
    if (fileAction.disabled) return;
    fileAction.disabled = true;
    try {
      await openProtectedFile(
        fileAction.dataset.secureFileUrl,
        fileAction.dataset.secureFileName || 'file',
        fileAction.dataset.secureOpen !== 'false',
      );
    } catch (error) {
      toast(error.message || 'Не удалось открыть файл.', 'error');
    } finally {
      fileAction.disabled = false;
    }
  });
  document.addEventListener('error', event => {
    const image = event.target;
    if (!(image instanceof HTMLImageElement)) return;
    const fallback = image.dataset.fallbackSrc;
    if (fallback && image.src !== new URL(fallback, location.href).href) image.src = fallback;
  }, true);
}

async function withBusyButton(button, callback, busyLabel = 'Подождите…') {
  if (!button || button.disabled) return;
  const original = button.innerHTML;
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  button.textContent = busyLabel;
  try {
    return await callback();
  } finally {
    button.disabled = false;
    button.removeAttribute('aria-busy');
    button.innerHTML = original;
  }
}

async function refreshChildApplication({ render = true } = {}) {
  await loadBootstrap();
  updateTopbar();
  if (render) await renderCurrentScreen();
}

function evidenceKind(file) {
  const mime = file?.type || '';
  if (mime.startsWith('image/')) return 'PHOTO';
  if (mime === 'application/pdf') return 'PDF';
  if (mime.startsWith('audio/')) return 'AUDIO';
  return 'FILE';
}

function createFileQueue(root, {
  inputSelector = '[data-file-input]',
  listSelector = '[data-file-queue]',
  maxFiles = 5,
  maxTotalBytes = 25 * 1024 * 1024,
  allowedKinds = null,
} = {}) {
  const queue = [];
  const list = root.querySelector(listSelector);

  const render = () => {
    if (!list) return;
    list.innerHTML = queue.length ? queue.map(item => `
      <div class="upload-file-row" data-queued-file="${attr(item.localId)}">
        <div class="upload-file-icon">${item.file.type.startsWith('image/') ? '🖼️' : item.file.type === 'application/pdf' ? '📕' : item.file.type.startsWith('audio/') ? '🎙️' : '📎'}</div>
        <div class="upload-file-info">
          <strong>${escapeHtml(item.file.name)}</strong>
          <small>${formatBytes(item.file.size)}${item.uploadedId ? ' · загружено' : item.error ? ` · ${escapeHtml(item.error)}` : ''}</small>
          <div class="upload-progress"><span data-upload-progress="${attr(item.localId)}" style="width:${item.uploadedId ? 100 : item.progress || 0}%"></span></div>
        </div>
        <button class="btn btn-small btn-ghost" type="button" data-remove-queued-file="${attr(item.localId)}" aria-label="Удалить ${attr(item.file.name)}">Удалить</button>
      </div>`).join('') : '<p class="card-subtitle">Файлы пока не выбраны.</p>';
  };

  const addFiles = files => {
    const nextFiles = Array.from(files || []);
    for (const file of nextFiles) {
      if (queue.length >= maxFiles) {
        toast(`Можно выбрать не более ${maxFiles} файлов.`, 'error');
        break;
      }
      if (file.size > 10 * 1024 * 1024) {
        toast(`${file.name}: файл больше 10 МБ.`, 'error');
        continue;
      }
      if (allowedKinds && !allowedKinds.includes(evidenceKind(file))) {
        toast(`${file.name}: этот тип файла не разрешён для задания.`, 'error');
        continue;
      }
      const currentTotal = queue.reduce((sum, item) => sum + item.file.size, 0);
      if (currentTotal + file.size > maxTotalBytes) {
        toast(`Общий размер файлов не должен превышать ${formatBytes(maxTotalBytes)}.`, 'error');
        continue;
      }
      queue.push({ localId: uuid(), file, uploadedId: null, progress: 0, error: '' });
    }
    render();
  };

  root.querySelectorAll(inputSelector).forEach(input => input.addEventListener('change', () => {
    addFiles(input.files);
    input.value = '';
  }));

  list?.addEventListener('click', async event => {
    const button = event.target.closest('[data-remove-queued-file]');
    if (!button) return;
    const index = queue.findIndex(item => item.localId === button.dataset.removeQueuedFile);
    if (index < 0) return;
    const [removed] = queue.splice(index, 1);
    render();
    if (removed.uploadedId) api(`/files/${removed.uploadedId}`, { method: 'DELETE' }).catch(() => {});
  });

  return {
    queue,
    render,
    async uploadAll(purpose) {
      for (const item of queue) {
        if (item.uploadedId) continue;
        item.error = '';
        render();
        const progressElement = list?.querySelector(`[data-upload-progress="${CSS.escape(item.localId)}"]`);
        try {
          const uploaded = await uploadFile(item.file, purpose, progressElement);
          item.uploadedId = uploaded.id;
          item.progress = 100;
        } catch (error) {
          item.error = error.message || 'Ошибка загрузки';
          render();
          throw error;
        }
        render();
      }
      return queue.map(item => item.uploadedId).filter(Boolean);
    },
  };
}

function assignmentEvidenceText(item) {
  if (item.evidenceMode === 'NONE') return 'Доказательство не требуется.';
  const names = {
    COMMENT: 'комментарий',
    PHOTO: 'фото',
    PDF: 'PDF',
    FILE: 'файл',
    AUDIO: 'аудио',
  };
  const allowed = (item.allowedEvidenceTypes || []).map(type => names[type] || type).join(', ');
  return `${item.evidenceMode === 'REQUIRED' ? 'Нужно' : 'Можно'} добавить: ${allowed || 'комментарий или файл'}.`;
}

function childAssignmentSort(items) {
  const order = { OPEN: 0, RETURNED: 0, SUBMITTED: 1, APPROVED: 2, DECLINED: 3, SKIPPED: 4, CANCELLED: 5 };
  return [...items].sort((a, b) => {
    const byStatus = (order[a.status] ?? 9) - (order[b.status] ?? 9);
    if (byStatus) return byStatus;
    const byTime = String(a.dueTime || '99:99').localeCompare(String(b.dueTime || '99:99'));
    if (byTime) return byTime;
    return String(a.createdAt || '').localeCompare(String(b.createdAt || ''));
  });
}

SCREENS['CHILD:today'] = async function renderChildToday(screen) {
  const currentDate = familyTodayIso();
  APP.childTodayDate ||= currentDate;
  if (APP.childTodayLastDate !== APP.childTodayDate) {
    APP.showAllToday = false;
    APP.childTodayLastDate = APP.childTodayDate;
  }
  const assignments = childAssignmentSort(await apiItems(`/assignments?dateFrom=${encodeURIComponent(APP.childTodayDate)}&dateTo=${encodeURIComponent(APP.childTodayDate)}`));
  const child = activeChild();
  const progress = APP.bootstrap.progress;
  const status = APP.childTodayStatus || 'ALL';
  const filtered = assignments.filter(item => {
    if (status === 'ACTION') return ['OPEN', 'RETURNED'].includes(item.status);
    if (status === 'WAITING') return item.status === 'SUBMITTED';
    if (status === 'DONE') return ['APPROVED', 'DECLINED', 'SKIPPED', 'CANCELLED'].includes(item.status);
    return true;
  });
  const focusLimit = Number(child?.dailyFocusLimit || 3);
  const visible = APP.showAllToday || status !== 'ALL' ? filtered : filtered.slice(0, focusLimit);
  const approved = assignments.filter(item => item.status === 'APPROVED').length;
  const relevantTotal = assignments.filter(item => !['CANCELLED', 'SKIPPED'].includes(item.status)).length;
  const nextAssignment = assignments.find(item => ['OPEN', 'RETURNED'].includes(item.status));
  const titleDate = APP.childTodayDate === currentDate ? 'Сегодня' : formatDate(APP.childTodayDate);

  screen.innerHTML = `
    ${pageHeader(titleDate, 'Выбери один небольшой шаг. Порядок можно менять.', `
      <div class="date-stepper" aria-label="Выбор даты">
        <button class="btn btn-ghost btn-icon" type="button" data-today-prev aria-label="Предыдущий день">←</button>
        <input class="input" type="date" data-child-today-date value="${attr(APP.childTodayDate)}" aria-label="Дата заданий">
        <button class="btn btn-ghost btn-icon" type="button" data-today-next aria-label="Следующий день">→</button>
      </div>`)}
    <section class="panel hero-child child-today-hero">
      <img src="/assets/murzala-front.png" alt="Мурзала">
      <div>
        <h1>Привет, ${escapeHtml(child?.shortName || child?.displayName || 'путешественник')}!</h1>
        <div class="hero-quote">Не весь путь. Только следующий шаг ✨</div>
        <div class="child-hero-stats">
          <span>Уровень <strong>${progress.level}</strong></span>
          <span><strong>${progress.xp}</strong> XP</span>
          <span><strong>${progress.stars}</strong> ⭐</span>
          ${APP.bootstrap.streak?.settings?.visibleToChild !== false ? `<span><strong>${APP.bootstrap.streak.current}</strong> 🔥 дней</span>` : ''}
        </div>
        <div class="hero-progress-copy"><strong>${approved}</strong> из <strong>${relevantTotal}</strong> заданий подтверждено</div>
        ${progressBar(relevantTotal ? approved / relevantTotal * 100 : 0, 'Задания на выбранный день')}
      </div>
    </section>
    <div class="today-toolbar panel panel-pad">
      <div class="segmented" role="tablist" aria-label="Фильтр заданий">
        <button type="button" class="${status === 'ALL' ? 'active' : ''}" data-today-status="ALL">Все · ${assignments.length}</button>
        <button type="button" class="${status === 'ACTION' ? 'active' : ''}" data-today-status="ACTION">Можно сделать · ${assignments.filter(item => ['OPEN', 'RETURNED'].includes(item.status)).length}</button>
        <button type="button" class="${status === 'WAITING' ? 'active' : ''}" data-today-status="WAITING">Ждут · ${assignments.filter(item => item.status === 'SUBMITTED').length}</button>
        <button type="button" class="${status === 'DONE' ? 'active' : ''}" data-today-status="DONE">История · ${assignments.filter(item => ['APPROVED', 'DECLINED', 'SKIPPED', 'CANCELLED'].includes(item.status)).length}</button>
      </div>
      ${APP.childTodayDate !== currentDate ? '<button class="btn btn-ghost" type="button" data-child-jump-today>Вернуться к сегодня</button>' : ''}
    </div>
    <div class="today-grid">
      <section>
        <div class="section-heading"><div><h2>Задания</h2><p>${status === 'ALL' && assignments.length > focusLimit && !APP.showAllToday ? `Показаны ${focusLimit} главных заданий.` : 'Все задания выбранной группы.'}</p></div></div>
        ${visible.length ? `<div class="grid grid-2">${visible.map(item => assignmentCard(item, 'CHILD')).join('')}</div>` : emptyState('🌙', 'Заданий здесь нет', APP.childTodayDate === currentDate ? 'Можно сделать паузу или посмотреть карту развития.' : 'Выберите другой день.', '<button class="btn btn-primary" type="button" data-empty-open-map>Открыть карту</button>')}
        ${status === 'ALL' && filtered.length > focusLimit ? `<div class="show-more-row"><button class="btn btn-ghost" type="button" data-toggle-today-all>${APP.showAllToday ? 'Показать только главные' : `Показать остальные (${filtered.length - focusLimit})`}</button></div>` : ''}
      </section>
      <aside class="stack">
        <section class="panel panel-pad nearest-step-card">
          <h2>Ближайший шаг</h2>
          ${nextAssignment ? `<div class="card-icon">${nextAssignment.skill?.icon || SKILL_ICONS[nextAssignment.skillKey] || '✨'}</div><h3>${escapeHtml(nextAssignment.title)}</h3><p>${escapeHtml(nextAssignment.completionCriterion || '')}</p><div class="meta-row">${rewardPills(nextAssignment.xpReward, nextAssignment.starsReward)}</div><button class="btn btn-primary" type="button" data-nearest-assignment="${attr(nextAssignment.id)}">Открыть шаг</button>` : '<div class="empty compact"><div class="empty-icon">✨</div><h3>Все шаги разобраны</h3><p>Можно посмотреть карту или свой путь.</p></div>'}
        </section>
        <section class="panel panel-pad">
          <h2>Мой прогресс</h2>
          <p class="card-subtitle">До следующего уровня${progress.nextMin ? `: ${Math.max(0, progress.nextMin - progress.xp)} XP` : ': достигнут максимум'}</p>
          ${progressBar(progress.percent, 'Прогресс уровня персонажа')}
          <div class="card-actions"><button class="btn btn-ghost" type="button" data-open-path>Открыть «Мой путь»</button></div>
        </section>
      </aside>
    </div>`;

  screen.querySelector('[data-today-prev]')?.addEventListener('click', () => { APP.childTodayDate = shiftIsoDate(APP.childTodayDate, -1); renderCurrentScreen(); });
  screen.querySelector('[data-today-next]')?.addEventListener('click', () => { APP.childTodayDate = shiftIsoDate(APP.childTodayDate, 1); renderCurrentScreen(); });
  screen.querySelector('[data-child-today-date]')?.addEventListener('change', event => { APP.childTodayDate = event.target.value || currentDate; renderCurrentScreen(); });
  screen.querySelector('[data-child-jump-today]')?.addEventListener('click', () => { APP.childTodayDate = currentDate; renderCurrentScreen(); });
  screen.querySelectorAll('[data-today-status]').forEach(button => button.addEventListener('click', () => { APP.childTodayStatus = button.dataset.todayStatus; APP.showAllToday = false; renderCurrentScreen(); }));
  screen.querySelector('[data-toggle-today-all]')?.addEventListener('click', () => { APP.showAllToday = !APP.showAllToday; renderCurrentScreen(); });
  screen.querySelectorAll('[data-assignment-open]').forEach(button => button.addEventListener('click', () => openChildAssignment(button.dataset.assignmentOpen)));
  screen.querySelector('[data-nearest-assignment]')?.addEventListener('click', event => openChildAssignment(event.currentTarget.dataset.nearestAssignment));
  screen.querySelector('[data-empty-open-map]')?.addEventListener('click', () => navigate('map'));
  screen.querySelector('[data-open-path]')?.addEventListener('click', () => navigate('path'));
};

async function openChildAssignment(id) {
  const [item, submissions] = await Promise.all([
    api(`/assignments/${id}`),
    api(`/assignments/${id}/submissions`),
  ]);
  const submissionHistory = submissions.length ? `<div class="stack">${[...submissions].reverse().map(submission => `
    <article class="card submission-card">
      <div class="card-head"><div class="card-icon">${submission.status === 'APPROVED' ? '✅' : submission.status === 'RETURNED' ? '↩️' : '📤'}</div><div style="flex:1"><strong>Отправка №${submission.version}</strong><div class="card-subtitle">${formatDate(submission.submittedAt, true)}</div></div>${statusChip(submission.status === 'PENDING' ? 'SUBMITTED' : submission.status)}</div>
      <p>${escapeHtml(submission.childComment || 'Без комментария.')}</p>
      ${submission.decisionComment ? `<div class="decision-note"><strong>Комментарий взрослого:</strong> ${escapeHtml(submission.decisionComment)}</div>` : ''}
      ${submission.files?.length ? `<div class="file-gallery">${submission.files.map(file => `<div>${filePreview(file)}<small>${escapeHtml(file.originalName)}</small></div>`).join('')}</div>` : '<p class="card-subtitle">Файлы не прикладывались.</p>'}
    </article>`).join('')}</div>` : '<p class="card-subtitle">Задание ещё не отправлялось.</p>';
  let footer = '';
  if (['OPEN', 'RETURNED'].includes(item.status)) {
    footer = `${item.status === 'OPEN' ? '<button class="btn btn-ghost" type="button" data-child-decline>Сейчас не получается</button>' : ''}<button class="btn btn-primary" type="button" data-child-submit>Я сделал(а) этот шаг</button>`;
  }
  openDialog({
    title: item.title,
    wide: true,
    body: `<div class="stack assignment-detail">
      <div class="meta-row">${statusChip(item.status)}<span>${escapeHtml(item.skill?.icon || '')} ${escapeHtml(item.skill?.name || item.skillKey)}</span>${item.type === 'LADDER' ? '<span class="status">🪜 Ступень лестницы</span>' : '<span class="status">Обычное задание</span>'}</div>
      ${item.returnReason ? `<div class="alert-card alert-returned"><strong>Что попросил исправить взрослый</strong><p>${escapeHtml(item.returnReason)}</p></div>` : ''}
      <section class="panel panel-pad"><h3>Что сделать</h3><p>${escapeHtml(item.details || 'Дополнительных подробностей нет.')}</p><h3>Как понять, что шаг готов</h3><p>${escapeHtml(item.completionCriterion)}</p><div class="meta-row"><span>${item.dueTime ? `🕒 ${escapeHtml(item.dueTime)}` : 'Без точного времени'}</span>${item.estimateMinutes ? `<span>⏱ ${item.estimateMinutes} мин</span>` : ''}<span>${formatDate(item.dueDate)}</span></div></section>
      ${item.goal ? `<section class="panel panel-pad"><h3>${escapeHtml(item.goal.name)}</h3><p class="card-subtitle">${escapeHtml(item.goal.ladderName || '')}</p><div class="step current"><div class="step-number">${Number(item.ladderStep?.order || 0) + 1}</div><div><strong>${escapeHtml(item.ladderStep?.title || '')}</strong><p>${escapeHtml(item.ladderStep?.instruction || '')}</p></div></div></section>` : ''}
      <section class="reward-explanation"><div>${rewardPills(item.xpReward, item.starsReward)}</div><p>${item.requiresApproval || item.type === 'LADDER' ? 'Награда появится после подтверждения взрослым.' : 'Награда начислится сразу после отправки.'}</p><p>${escapeHtml(assignmentEvidenceText(item))}</p></section>
      ${item.status === 'DECLINED' && item.declineReason ? `<section class="panel panel-pad"><h3>Почему сейчас не получилось</h3><p>${escapeHtml(item.declineReason.comment || item.declineReason.code || 'Причина не указана.')}</p><p class="card-subtitle">Штрафа за это нет. Взрослый сможет уменьшить шаг или выбрать другое время.</p></section>` : ''}
      <section><h3>История отправок</h3>${submissionHistory}</section>
    </div>`,
    footer,
    onOpen(wrapper, close) {
      wrapper.querySelector('[data-child-submit]')?.addEventListener('click', () => { close(); openChildSubmission(item); });
      wrapper.querySelector('[data-child-decline]')?.addEventListener('click', () => { close(); openChildDecline(item); });
    },
  });
}

function openChildSubmission(item) {
  const allowedKinds = (item.allowedEvidenceTypes || []).filter(type => type !== 'COMMENT');
  const accept = [];
  if (allowedKinds.includes('PHOTO')) accept.push('image/jpeg', 'image/png', 'image/webp', 'image/heic');
  if (allowedKinds.includes('PDF')) accept.push('application/pdf');
  if (allowedKinds.includes('AUDIO')) accept.push('audio/mpeg', 'audio/mp4', 'audio/webm');
  if (allowedKinds.includes('FILE')) accept.push('text/plain');
  openDialog({
    title: item.status === 'RETURNED' ? 'Отправить исправленный шаг' : 'Отправить выполненный шаг',
    wide: true,
    body: `<form class="form" id="child-submission-form">
      <div class="panel panel-pad"><strong>${escapeHtml(item.title)}</strong><p>${escapeHtml(assignmentEvidenceText(item))}</p></div>
      <div class="field"><label for="child-submission-comment">Комментарий</label><textarea class="textarea" id="child-submission-comment" name="childComment" maxlength="1000" placeholder="Что получилось, что было удобно или трудно"></textarea></div>
      ${allowedKinds.length ? `<div class="file-drop"><span class="field-label">Файлы</span><p class="card-subtitle">До 5 файлов, каждый до 10 МБ.</p><div class="file-picker-actions">${allowedKinds.includes('PHOTO') ? `<label class="btn btn-ghost">📷 Сделать фото<input class="sr-only" type="file" data-file-input accept="image/*" capture="environment"></label>` : ''}<label class="btn btn-ghost">📎 Выбрать файл<input class="sr-only" type="file" data-file-input multiple accept="${attr(accept.join(','))}"></label></div><div class="upload-file-list" data-file-queue></div></div>` : ''}
      <div class="dialog-form-actions"><button class="btn btn-primary" type="submit">Отправить взрослому</button></div>
    </form>`,
    onOpen(wrapper, close) {
      const form = wrapper.querySelector('#child-submission-form');
      const queue = createFileQueue(wrapper, { allowedKinds, maxFiles: 5, maxTotalBytes: 25 * 1024 * 1024 });
      queue.render();
      form.addEventListener('submit', async event => {
        event.preventDefault();
        const button = form.querySelector('[type="submit"]');
        await withBusyButton(button, async () => {
          const comment = form.elements.childComment.value.trim();
          const commentAllowed = (item.allowedEvidenceTypes || []).includes('COMMENT');
          if (item.evidenceMode === 'REQUIRED' && !(commentAllowed && comment) && !queue.queue.length) {
            showFormErrors(form, { fieldErrors: { childComment: 'Добавьте разрешённый комментарий или файл' } });
            return;
          }
          try {
            const fileIds = await queue.uploadAll('ASSIGNMENT_EVIDENCE');
            const result = await api(`/assignments/${item.id}/submit`, {
              method: 'POST',
              body: { childComment: comment, fileIds },
              idempotent: true,
            });
            close();
            toast(result.status === 'APPROVED' ? 'Шаг выполнен, награда начислена!' : 'Шаг отправлен взрослому.');
            await refreshChildApplication();
          } catch (error) {
            showFormErrors(form, error);
          }
        }, 'Отправляем…');
      });
    },
  });
}

function openChildDecline(item) {
  openDialog({
    title: 'Сейчас не получается',
    body: `<form class="form" id="child-decline-form">
      <p>Это не создаёт штраф. Взрослый увидит, что шаг нужно изменить или перенести.</p>
      <div class="field"><label for="decline-reason-code">Что поможет</label><select class="select" id="decline-reason-code" name="reasonCode"><option value="NEED_SMALLER_STEP">Нужен шаг меньше</option><option value="NEED_OTHER_TIME">Нужно другое время</option><option value="DO_NOT_UNDERSTAND">Не понимаю задание</option><option value="OTHER">Другое</option></select></div>
      <div class="field"><label for="decline-comment">Комментарий, необязательно</label><textarea class="textarea" id="decline-comment" name="comment" maxlength="300"></textarea></div>
      <button class="btn btn-primary" type="submit">Сообщить взрослому</button>
    </form>`,
    onOpen(wrapper, close) {
      const form = wrapper.querySelector('form');
      form.addEventListener('submit', async event => {
        event.preventDefault();
        const button = form.querySelector('[type="submit"]');
        await withBusyButton(button, async () => {
          try {
            const values = formValues(form);
            await api(`/assignments/${item.id}/decline`, { method: 'POST', body: values, idempotent: true });
            close();
            toast('Взрослый получил сообщение. Штрафа нет.');
            await refreshChildApplication();
          } catch (error) {
            showFormErrors(form, error);
          }
        });
      });
    },
  });
}

function childSkillCard(skill, recommendedSkillKey) {
  const percent = skill.currentLevel >= 5 ? 100 : skill.nextThreshold ? skill.completedGoals / skill.nextThreshold * 100 : 0;
  const background = skill.mapBackgroundAsset?.displayUrl ? assetImage(skill.mapBackgroundAsset, 'skill-card-bg', '/assets/image-placeholder.svg', '') : '';
  const icon = skill.iconAsset?.fileId ? assetImage(skill.iconAsset, 'skill-icon-image', '/assets/image-placeholder.svg', skill.displayName, 'thumbnail') : `<span>${skill.icon || SKILL_ICONS[skill.key] || '✨'}</span>`;
  return `<article class="card skill-card ${skill.key === recommendedSkillKey ? 'recommended' : ''}" data-skill-color="${attr(skill.color || 'blue')}">
    ${background}
    <div>
      <div class="card-head"><div class="card-icon">${icon}</div><div style="flex:1"><h2 class="card-title">${escapeHtml(skill.displayName)}</h2><div class="card-subtitle">Уровень ${skill.currentLevel} · ${escapeHtml(skill.levelName)}</div></div>${skill.key === recommendedSkillKey ? '<span class="status" data-status="ACTIVE">Ближайший шаг</span>' : ''}</div>
      <p class="card-body">${escapeHtml(skill.description)}</p>
    </div>
    <div>
      <div class="meta-row"><span>${skill.completedGoals} завершённых целей</span><span>${skill.activeGoals} в работе</span></div>
      <div style="margin-top:10px">${progressBar(percent, skill.displayName)}</div>
      <div class="levels">${skill.levelNames.map((name, index) => `<span class="level-node ${index + 1 <= skill.currentLevel ? 'done' : ''} ${index + 1 === skill.currentLevel ? 'current' : ''}" title="${attr(name)}">${index + 1}</span>`).join('')}</div>
      <div class="card-actions"><button class="btn btn-primary" type="button" data-open-child-skill="${attr(skill.key)}">Открыть зону</button></div>
    </div>
  </article>`;
}

SCREENS['CHILD:map'] = async function renderChildMap(screen) {
  const data = await api(`/children/${APP.activeChildId}/map`);
  screen.innerHTML = `
    ${pageHeader('Карта', 'Шесть направлений развития. Все зоны доступны для просмотра.')}
    <section class="map-intro panel panel-pad"><div><strong>Как читать карту</strong><p>Уровень скилла растёт от числа завершённых целей. XP и звёзды считаются отдельно.</p></div><span class="status" data-status="ACTIVE">Ближайший шаг отмечен текстом</span></section>
    <div class="child-map-grid">${data.zones.map(skill => childSkillCard(skill, data.recommendedSkillKey)).join('')}</div>`;
  screen.querySelectorAll('[data-open-child-skill]').forEach(button => button.addEventListener('click', () => openChildSkillDetails(button.dataset.openChildSkill)));
};

async function openChildSkillDetails(skillKey) {
  APP.childMapSkillKey = skillKey;
  const [data, assignments] = await Promise.all([
    api(`/children/${APP.activeChildId}/skills/${skillKey}/progress`),
    apiItems(`/assignments?skillKey=${encodeURIComponent(skillKey)}`),
  ]);
  const skill = data.skill;
  const activeAssignments = assignments.filter(item => ['OPEN', 'RETURNED', 'SUBMITTED'].includes(item.status));
  const goalHtml = goal => {
    const related = activeAssignments.filter(item => item.goalId === goal.id);
    return `<article class="card goal-progress-card">
      <div class="card-head"><div class="card-icon">🪜</div><div style="flex:1"><h3 class="card-title">${escapeHtml(goal.name)}</h3><div class="card-subtitle">${escapeHtml(goal.ladderName)} · ${goal.progress.completedSteps}/${goal.progress.totalSteps} ступеней</div></div>${statusChip(goal.status)}</div>
      <p>${escapeHtml(goal.description || '')}</p>
      ${progressBar(goal.progress.progressPercent, goal.name)}
      <div class="step-list" style="margin-top:14px">${goal.progress.steps.map(step => {
        const current = step.id === goal.progress.currentStepId;
        const stateClass = step.isCompleted ? 'done' : current ? 'current' : 'future';
        return `<div class="step ${stateClass}"><div class="step-number">${step.isCompleted ? '✓' : step.order + 1}</div><div><div class="step-title-row"><strong>${escapeHtml(step.title)}</strong>${current ? '<span class="status" data-status="PENDING">Сейчас</span>' : !step.isCompleted ? '<span class="status">Будущая ступень</span>' : ''}</div><div class="card-subtitle">${step.completedRepetitions}/${step.requiredRepetitions} повторений</div>${current || step.isCompleted ? `<p>${escapeHtml(step.instruction)}</p><small>Готово, когда: ${escapeHtml(step.completionCriterion)}</small>` : ''}</div></div>`;
      }).join('')}</div>
      ${related.length ? `<div class="related-assignments"><strong>Связанные задания</strong>${related.map(item => `<button class="related-assignment" type="button" data-child-skill-assignment="${attr(item.id)}"><span>${escapeHtml(item.title)}</span>${statusChip(item.status)}</button>`).join('')}</div>` : ''}
    </article>`;
  };
  openDialog({
    title: skill.displayName,
    wide: true,
    body: `<div class="stack">
      <section class="panel panel-pad"><div class="card-head"><div class="card-icon">${skill.iconAsset?.fileId ? assetImage(skill.iconAsset, 'skill-icon-image', '/assets/image-placeholder.svg', skill.displayName, 'thumbnail') : skill.icon}</div><div><h3>${escapeHtml(skill.displayName)}</h3><p>${escapeHtml(skill.description)}</p></div></div><div class="level-road">${skill.levelNames.map((name, index) => { const number = index + 1; const state = number < skill.currentLevel ? 'done' : number === skill.currentLevel ? 'current' : 'future'; return `<div class="level-road-item ${state}"><span>${number}</span><strong>${escapeHtml(name)}</strong><small>Порог: ${skill.thresholds[index]} целей</small></div>`; }).join('')}</div><p class="card-subtitle">Завершено целей: ${skill.completedGoals}. ${skill.nextThreshold ? `Следующий уровень — ${skill.nextThreshold}.` : 'Достигнут максимальный уровень.'}</p></section>
      <section><h3>Цели в работе</h3>${data.activeGoals.length ? `<div class="grid grid-2">${data.activeGoals.map(goalHtml).join('')}</div>` : emptyState('🌱', 'Взрослый пока не добавил цель', 'Когда появится цель, здесь будет видна её лестница.')}</section>
      ${data.completedGoals.length ? `<section><h3>Завершённые цели</h3><div class="grid grid-2">${data.completedGoals.map(goalHtml).join('')}</div></section>` : ''}
    </div>`,
    onOpen(wrapper, close) {
      wrapper.querySelectorAll('[data-child-skill-assignment]').forEach(button => button.addEventListener('click', () => { close(); openChildAssignment(button.dataset.childSkillAssignment); }));
    },
  });
}

// --- Child character -------------------------------------------------------------

const CHARACTER_EVENT_LABELS = {
  CHARACTER_LEVEL_CHANGED: 'Изменился уровень персонажа',
  ARTIFACT_PURCHASED: 'Куплен артефакт',
  ARTIFACT_EQUIPPED: 'Артефакт надет',
  ARTIFACT_UNEQUIPPED: 'Артефакт снят',
  CHARACTER_UPDATED: 'Обновлён профиль персонажа',
};

function characterEventDescription(event, artifacts = []) {
  const artifactId = event?.payload?.artifactId;
  const artifact = artifacts.find(item => item.id === artifactId);
  if (event.type === 'ARTIFACT_EQUIPPED') return `${artifact?.title || 'Артефакт'} · ${SLOT_LABELS[event.payload?.slot] || event.payload?.slot || 'слот'}`;
  if (event.type === 'ARTIFACT_UNEQUIPPED') return `${artifact?.title || 'Артефакт'} снят со слота «${SLOT_LABELS[event.payload?.slot] || event.payload?.slot || '—'}»`;
  if (event.type === 'ARTIFACT_PURCHASED') return artifact?.title || 'Предмет добавлен в инвентарь';
  if (event.type === 'CHARACTER_LEVEL_CHANGED') {
    const from = event.payload?.fromLevel ?? event.payload?.oldLevel;
    const to = event.payload?.toLevel ?? event.payload?.newLevel;
    return from != null && to != null ? `Уровень ${from} → ${to}` : 'Уровень пересчитан по текущему XP';
  }
  return 'Изменения сохранены';
}

function artifactImage(item, className = 'store-card-image', variant = 'display') {
  return assetImage(item?.image, className, '/assets/artifact-placeholder.svg', item?.title || 'Артефакт', variant);
}

async function equipChildArtifact(artifactId, button = null) {
  const execute = async () => {
    await api(`/children/${APP.activeChildId}/artifacts/${artifactId}/equip`, { method: 'POST', idempotent: true });
    toast('Артефакт надет.');
    await refreshChildApplication();
  };
  if (button) return withBusyButton(button, execute, 'Надеваем…');
  return execute();
}

async function unequipChildArtifact(artifactId, button = null) {
  const execute = async () => {
    await api(`/children/${APP.activeChildId}/artifacts/${artifactId}/unequip`, { method: 'POST', idempotent: true });
    toast('Артефакт снят и остался в инвентаре.');
    await refreshChildApplication();
  };
  if (button) return withBusyButton(button, execute, 'Снимаем…');
  return execute();
}

async function openArtifactPreview(item, character = null, { allowPurchase = false } = {}) {
  const currentCharacter = character || await api(`/children/${APP.activeChildId}/character`);
  const isEquipped = Boolean(item.equippedSlot);
  const canEquip = Boolean(item.owned && item.availableByLevel);
  const canBuy = Boolean(!item.owned && item.availableByLevel && APP.bootstrap.progress.stars >= item.priceStars);
  openDialog({
    title: `Примерка: ${item.title}`,
    wide: true,
    body: `<div class="artifact-preview-layout">
      <section class="character-preview-stage frame-${attr(currentCharacter.frameColor || 'cyan')}">
        ${assetImage(currentCharacter.portrait, 'character-preview-portrait', currentCharacter.basePlaceholderKey === 'murzala-portrait' ? '/assets/murzala-portrait.png' : '/assets/murzala-front.png', currentCharacter.name)}
        <div class="try-on-artifact try-on-${attr(item.slot.toLowerCase())}">${artifactImage(item, 'try-on-artifact-image', 'thumbnail')}</div>
        <div class="character-name"><strong>${escapeHtml(currentCharacter.name)}</strong><small>Так выглядит примерка. Она не сохраняется автоматически.</small></div>
      </section>
      <section class="panel panel-pad stack">
        <div class="card-head"><div class="card-icon">✨</div><div><h3 class="card-title">${escapeHtml(item.title)}</h3><div class="card-subtitle">${escapeHtml(SLOT_LABELS[item.slot] || item.slot)} · ${escapeHtml(STATUS_LABELS[item.rarity] || item.rarity)}</div></div></div>
        <p>${escapeHtml(item.description || 'Описание пока не добавлено.')}</p>
        <div class="meta-row"><span class="reward star">${item.priceStars} ⭐</span><span>Нужен уровень ${item.requiredLevel}+</span>${item.owned ? '<span class="status" data-status="ACTIVE">В инвентаре</span>' : ''}</div>
        ${!item.availableByLevel ? '<div class="alert-card"><strong>Пока недоступно</strong><p>Сначала повысь уровень персонажа.</p></div>' : ''}
        <div class="card-actions">
          ${isEquipped ? `<button class="btn btn-ghost" type="button" data-preview-unequip="${attr(item.id)}">Снять</button>` : canEquip ? `<button class="btn btn-primary" type="button" data-preview-equip="${attr(item.id)}">Надеть</button>` : ''}
          ${allowPurchase && !item.owned ? `<button class="btn btn-primary" type="button" data-preview-purchase="${attr(item.id)}" ${canBuy ? '' : 'disabled'}>${APP.bootstrap.progress.stars < item.priceStars ? 'Не хватает звёзд' : !item.availableByLevel ? `Нужен уровень ${item.requiredLevel}` : 'Купить'}</button>` : ''}
        </div>
      </section>
    </div>`,
    onOpen(wrapper, close) {
      wrapper.querySelector('[data-preview-equip]')?.addEventListener('click', async event => {
        try { close(); await equipChildArtifact(event.currentTarget.dataset.previewEquip); } catch (error) { toast(error.message, 'error'); }
      });
      wrapper.querySelector('[data-preview-unequip]')?.addEventListener('click', async event => {
        try { close(); await unequipChildArtifact(event.currentTarget.dataset.previewUnequip); } catch (error) { toast(error.message, 'error'); }
      });
      wrapper.querySelector('[data-preview-purchase]')?.addEventListener('click', () => { close(); openArtifactPurchase(item); });
    },
  });
}

function openCharacterSettings(character) {
  let uploadedFileId = null;
  let uploadInProgress = false;
  let saved = false;
  let localPreviewUrl = '';
  const fallbackUrl = character.basePlaceholderKey === 'murzala-portrait' ? '/assets/murzala-portrait.png' : '/assets/murzala-front.png';
  const dialog = openDialog({
    title: 'Настроить персонажа',
    wide: true,
    body: `<form class="form" id="character-settings-form">
      <div class="character-settings-grid">
        <div class="portrait-editor panel panel-pad">
          <div class="portrait-preview frame-${attr(character.frameColor || 'cyan')}">${assetImage(character.portrait, 'portrait-preview-image', fallbackUrl, character.name)}</div>
          <div class="field file-drop">
            <label for="character-portrait-file">Изображение персонажа</label>
            <input id="character-portrait-file" type="file" name="portraitFile" accept="image/jpeg,image/png,image/webp,image/heic">
            <small>JPEG, PNG, WebP или HEIC, до 10 МБ. После выбора файл действительно загружается на сервер.</small>
            <div class="upload-progress"><span data-character-upload-progress></span></div>
            <div class="upload-state" data-character-upload-state>Новое изображение не выбрано.</div>
          </div>
          <label class="checkbox"><input type="checkbox" name="removePortrait"><span>Удалить пользовательское изображение и вернуть системный образ</span></label>
        </div>
        <div class="stack">
          <div class="field"><label for="character-name">Имя персонажа</label><input class="input" id="character-name" name="name" value="${attr(character.name)}" maxlength="40" required></div>
          <div class="field"><label for="character-motto">Девиз</label><textarea class="textarea" id="character-motto" name="motto" maxlength="120">${escapeHtml(character.motto || '')}</textarea></div>
          <div class="field"><label for="character-frame">Цвет рамки</label><select class="select" id="character-frame" name="frameColor">${['cyan','blue','violet','pink','green','amber'].map(value => `<option value="${value}" ${character.frameColor === value ? 'selected' : ''}>${({cyan:'Голубой',blue:'Синий',violet:'Фиолетовый',pink:'Розовый',green:'Зелёный',amber:'Золотой'})[value]}</option>`).join('')}</select></div>
          <div class="field"><label for="character-placeholder">Системный образ</label><select class="select" id="character-placeholder" name="basePlaceholderKey"><option value="murzala-front" ${character.basePlaceholderKey !== 'murzala-portrait' ? 'selected' : ''}>Мурзала — полный рост</option><option value="murzala-portrait" ${character.basePlaceholderKey === 'murzala-portrait' ? 'selected' : ''}>Мурзала — портрет</option></select><small>Используется до загрузки изображения и как безопасный fallback.</small></div>
          <div class="dialog-form-actions"><button class="btn btn-ghost" type="button" data-character-cancel>Отмена</button><button class="btn btn-primary" type="submit" data-character-save>Сохранить</button></div>
        </div>
      </div>
    </form>`,
    onClose() {
      if (localPreviewUrl) URL.revokeObjectURL(localPreviewUrl);
      if (!saved && uploadedFileId) api(`/files/${uploadedFileId}`, { method: 'DELETE' }).catch(() => {});
    },
    onOpen(wrapper, close) {
      const form = wrapper.querySelector('#character-settings-form');
      const fileInput = form.elements.portraitFile;
      const removeInput = form.elements.removePortrait;
      const saveButton = wrapper.querySelector('[data-character-save]');
      const state = wrapper.querySelector('[data-character-upload-state]');
      const progress = wrapper.querySelector('[data-character-upload-progress]');
      const preview = wrapper.querySelector('.portrait-preview-image');
      const updatePreviewFrame = () => {
        const holder = wrapper.querySelector('.portrait-preview');
        holder.className = `portrait-preview frame-${form.elements.frameColor.value}`;
      };
      form.elements.frameColor.addEventListener('change', updatePreviewFrame);
      form.elements.basePlaceholderKey.addEventListener('change', () => {
        if (uploadedFileId || localPreviewUrl || character.portrait?.fileId) return;
        preview.src = form.elements.basePlaceholderKey.value === 'murzala-portrait' ? '/assets/murzala-portrait.png' : '/assets/murzala-front.png';
      });
      removeInput.addEventListener('change', () => {
        if (removeInput.checked && !uploadedFileId) {
          preview.removeAttribute('data-protected-src');
          preview.src = form.elements.basePlaceholderKey.value === 'murzala-portrait' ? '/assets/murzala-portrait.png' : '/assets/murzala-front.png';
        }
      });
      fileInput.addEventListener('change', async () => {
        const file = fileInput.files?.[0];
        if (!file) return;
        if (file.size > 10 * 1024 * 1024) {
          fileInput.value = '';
          state.textContent = 'Файл больше 10 МБ.';
          state.classList.add('error-text');
          return;
        }
        if (!['image/jpeg','image/png','image/webp','image/heic'].includes(file.type)) {
          fileInput.value = '';
          state.textContent = 'Этот формат изображения не поддерживается.';
          state.classList.add('error-text');
          return;
        }
        removeInput.checked = false;
        if (localPreviewUrl) URL.revokeObjectURL(localPreviewUrl);
        localPreviewUrl = URL.createObjectURL(file);
        preview.removeAttribute('data-protected-src');
        preview.src = localPreviewUrl;
        if (uploadedFileId) {
          api(`/files/${uploadedFileId}`, { method: 'DELETE' }).catch(() => {});
          uploadedFileId = null;
        }
        uploadInProgress = true;
        saveButton.disabled = true;
        state.classList.remove('error-text');
        state.textContent = 'Загрузка…';
        progress.style.width = '0%';
        try {
          const uploaded = await uploadFile(file, 'GRAPHIC_ASSET', progress);
          uploadedFileId = uploaded.id;
          state.textContent = `Загружено: ${file.name} · ${formatBytes(file.size)}`;
        } catch (error) {
          state.textContent = error.message || 'Не удалось загрузить изображение.';
          state.classList.add('error-text');
          toast(state.textContent, 'error');
        } finally {
          uploadInProgress = false;
          saveButton.disabled = false;
        }
      });
      wrapper.querySelector('[data-character-cancel]').addEventListener('click', close);
      form.addEventListener('submit', async event => {
        event.preventDefault();
        if (uploadInProgress) return;
        const values = formValues(form);
        await withBusyButton(saveButton, async () => {
          try {
            const body = {
              name: values.name,
              motto: values.motto,
              frameColor: values.frameColor,
              basePlaceholderKey: values.basePlaceholderKey,
              expectedRevision: character.revision,
            };
            if (uploadedFileId) body.portraitFileId = uploadedFileId;
            else if (values.removePortrait) body.removePortrait = true;
            await api(`/children/${APP.activeChildId}/character`, { method: 'PATCH', body });
            saved = true;
            close();
            toast('Персонаж сохранён.');
            await renderCurrentScreen();
          } catch (error) {
            showFormErrors(form, error);
          }
        }, 'Сохраняем…');
      });
    },
  });
  return dialog;
}

SCREENS['CHILD:character'] = async function renderChildCharacter(screen) {
  const [character, events] = await Promise.all([
    api(`/children/${APP.activeChildId}/character`),
    api(`/children/${APP.activeChildId}/character/events`),
  ]);
  APP.characterSlotFilter ||= 'ALL';
  APP.characterAvailabilityFilter ||= 'ALL';
  const inventory = character.inventory.filter(item => {
    if (APP.characterSlotFilter !== 'ALL' && item.slot !== APP.characterSlotFilter) return false;
    if (APP.characterAvailabilityFilter === 'EQUIPPABLE' && (!item.availableByLevel || item.equippedSlot)) return false;
    if (APP.characterAvailabilityFilter === 'EQUIPPED' && !item.equippedSlot) return false;
    return true;
  });
  const fallbackUrl = character.basePlaceholderKey === 'murzala-portrait' ? '/assets/murzala-portrait.png' : '/assets/murzala-front.png';
  const equipment = Object.entries(SLOT_LABELS).map(([slot, label]) => {
    const item = character.equipment?.[slot];
    return `<article class="slot ${item ? 'filled' : ''}">
      <div class="slot-label">${escapeHtml(label)}</div>
      ${item ? `${artifactImage(item, 'slot-artifact-image', 'thumbnail')}<strong>${escapeHtml(item.title)}</strong><div class="slot-actions"><button class="btn btn-small btn-ghost" type="button" data-character-preview="${attr(item.id)}">Открыть</button><button class="btn btn-small btn-ghost" type="button" data-character-unequip="${attr(item.id)}">Снять</button></div>` : '<span class="slot-empty-icon">＋</span><small>Пусто</small>'}
    </article>`;
  }).join('');
  const overlays = Object.entries(character.equipment || {}).filter(([, item]) => item).map(([slot, item]) => `<div class="equipped-overlay equipped-${attr(slot.toLowerCase())}" title="${attr(item.title)}">${artifactImage(item, 'equipped-overlay-image', 'thumbnail')}</div>`).join('');
  const eventArtifacts = character.inventory;

  screen.innerHTML = `
    ${pageHeader('Персонаж', 'XP определяет уровень. Купленные артефакты остаются в инвентаре.', '<button class="btn btn-primary" type="button" data-edit-character>Настроить персонажа</button>')}
    <div class="character-layout">
      <section class="panel character-stage frame-${attr(character.frameColor || 'cyan')}">
        <div class="character-stage-visual">${assetImage(character.portrait, 'character-main-portrait', fallbackUrl, character.name)}${overlays}</div>
        <div class="character-name"><h2>${escapeHtml(character.name)}</h2><p>${escapeHtml(character.motto || 'Только следующий шаг ✨')}</p></div>
        <div class="character-level-badge">Уровень ${character.level}</div>
        <div class="character-xp"><div><strong>${character.xp} XP</strong><span>${character.nextMin ? `до уровня ${character.level + 1}: ${Math.max(0, character.nextMin - character.xp)} XP` : 'максимальный уровень'}</span></div>${progressBar(character.percent, 'Прогресс уровня персонажа')}</div>
      </section>
      <div class="stack">
        <section class="panel panel-pad"><div class="section-heading"><div><h2>Экипировка</h2><p>В каждом слоте одновременно находится не более одного артефакта.</p></div></div><div class="equipment-grid">${equipment}</div></section>
        <section class="panel panel-pad">
          <div class="section-heading"><div><h2>Инвентарь</h2><p>${character.inventory.length} предметов куплено навсегда.</p></div><button class="btn btn-ghost" type="button" data-character-open-store>Открыть магазин</button></div>
          <div class="inventory-filters"><div class="field"><label for="inventory-slot-filter">Слот</label><select class="select" id="inventory-slot-filter" data-character-slot-filter><option value="ALL">Все слоты</option>${Object.entries(SLOT_LABELS).map(([key, label]) => `<option value="${key}" ${APP.characterSlotFilter === key ? 'selected' : ''}>${escapeHtml(label)}</option>`).join('')}</select></div><div class="field"><label for="inventory-state-filter">Состояние</label><select class="select" id="inventory-state-filter" data-character-state-filter><option value="ALL" ${APP.characterAvailabilityFilter === 'ALL' ? 'selected' : ''}>Все</option><option value="EQUIPPABLE" ${APP.characterAvailabilityFilter === 'EQUIPPABLE' ? 'selected' : ''}>Можно надеть</option><option value="EQUIPPED" ${APP.characterAvailabilityFilter === 'EQUIPPED' ? 'selected' : ''}>Надето</option></select></div></div>
          ${inventory.length ? `<div class="grid grid-3 inventory-grid">${inventory.map(item => `<article class="card artifact-card rarity-${attr(item.rarity.toLowerCase())}">${artifactImage(item)}<div class="card-head" style="margin-top:12px"><div style="flex:1"><h3 class="card-title">${escapeHtml(item.title)}</h3><div class="card-subtitle">${escapeHtml(SLOT_LABELS[item.slot] || item.slot)} · ${escapeHtml(STATUS_LABELS[item.rarity] || item.rarity)}</div></div>${item.equippedSlot ? '<span class="status" data-status="ACTIVE">Надето</span>' : ''}</div><p class="card-body">${escapeHtml(item.description || '')}</p><div class="meta-row"><span>Уровень ${item.requiredLevel}+</span>${!item.availableByLevel ? '<span class="status" data-status="RETURNED">Сейчас недоступно</span>' : ''}${item.archivedAt ? '<span class="status">Скрыт из магазина</span>' : ''}</div><div class="card-actions"><button class="btn btn-ghost" type="button" data-character-preview="${attr(item.id)}">Примерить</button>${item.equippedSlot ? `<button class="btn btn-ghost" type="button" data-character-unequip="${attr(item.id)}">Снять</button>` : `<button class="btn btn-primary" type="button" data-character-equip="${attr(item.id)}" ${item.availableByLevel ? '' : 'disabled'}>Надеть</button>`}</div></article>`).join('')}</div>` : emptyState('🎒', 'В этой группе пусто', character.inventory.length ? 'Измените фильтр.' : 'Купленные артефакты появятся здесь.', '<button class="btn btn-primary" type="button" data-empty-character-store>Открыть магазин</button>')}
        </section>
        <section class="panel panel-pad"><h2>Последние изменения</h2>${events.length ? `<div class="timeline compact-timeline">${events.slice(0, 8).map(event => `<article class="timeline-item"><span class="timeline-dot"></span><div><strong>${escapeHtml(CHARACTER_EVENT_LABELS[event.type] || event.type)}</strong><p>${escapeHtml(characterEventDescription(event, eventArtifacts))}</p><small>${formatDate(event.occurredAt || event.createdAt, true)}</small></div></article>`).join('')}</div>` : '<p class="card-subtitle">История появится после настройки, покупки или экипировки.</p>'}</section>
      </div>
    </div>`;

  const byId = id => character.inventory.find(item => item.id === id) || Object.values(character.equipment || {}).find(item => item?.id === id);
  screen.querySelector('[data-edit-character]')?.addEventListener('click', () => openCharacterSettings(character));
  screen.querySelector('[data-character-open-store]')?.addEventListener('click', () => navigate('store'));
  screen.querySelector('[data-empty-character-store]')?.addEventListener('click', () => navigate('store'));
  screen.querySelector('[data-character-slot-filter]')?.addEventListener('change', event => { APP.characterSlotFilter = event.target.value; renderCurrentScreen(); });
  screen.querySelector('[data-character-state-filter]')?.addEventListener('change', event => { APP.characterAvailabilityFilter = event.target.value; renderCurrentScreen(); });
  screen.querySelectorAll('[data-character-preview]').forEach(button => button.addEventListener('click', () => { const item = byId(button.dataset.characterPreview); if (item) openArtifactPreview(item, character); }));
  screen.querySelectorAll('[data-character-equip]').forEach(button => button.addEventListener('click', async () => { try { await equipChildArtifact(button.dataset.characterEquip, button); } catch (error) { toast(error.message, 'error'); } }));
  screen.querySelectorAll('[data-character-unequip]').forEach(button => button.addEventListener('click', async () => { try { await unequipChildArtifact(button.dataset.characterUnequip, button); } catch (error) { toast(error.message, 'error'); } }));
};

// --- Child store -----------------------------------------------------------------

function rewardImage(item, className = 'store-card-image', variant = 'display') {
  return assetImage(item?.image, className, '/assets/reward-placeholder.svg', item?.title || 'Награда', variant);
}

function openRewardPurchase(item) {
  const before = Number(APP.bootstrap.progress.stars || 0);
  const after = Math.max(0, before - Number(item.priceStars || 0));
  openDialog({
    title: 'Купить награду',
    body: `<div class="purchase-dialog stack">
      <div class="purchase-preview">${rewardImage(item, 'purchase-image')}</div>
      <div><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.description || 'Описание пока не добавлено.')}</p></div>
      <div class="balance-preview"><span>Сейчас <strong>${before} ⭐</strong></span><span class="balance-arrow">→</span><span>После покупки <strong>${after} ⭐</strong></span></div>
      <p class="card-subtitle">После покупки взрослый увидит заказ. XP не изменится.</p>
      <div class="dialog-form-actions"><button class="btn btn-ghost" type="button" data-purchase-cancel>Отмена</button><button class="btn btn-primary" type="button" data-confirm-reward-purchase>Купить за ${item.priceStars} ⭐</button></div>
    </div>`,
    onOpen(wrapper, close) {
      wrapper.querySelector('[data-purchase-cancel]').addEventListener('click', close);
      const button = wrapper.querySelector('[data-confirm-reward-purchase]');
      button.addEventListener('click', async () => {
        await withBusyButton(button, async () => {
          try {
            await api(`/store/items/${item.id}/purchase`, { method: 'POST', idempotent: true });
            close();
            toast('Награда заказана. Взрослый получил уведомление.');
            await refreshChildApplication();
          } catch (error) {
            toast(error.message, 'error');
          }
        }, 'Покупаем…');
      });
    },
  });
}

function openArtifactPurchase(item) {
  const before = Number(APP.bootstrap.progress.stars || 0);
  const after = Math.max(0, before - Number(item.priceStars || 0));
  openDialog({
    title: 'Купить артефакт',
    body: `<div class="purchase-dialog stack">
      <div class="purchase-preview">${artifactImage(item, 'purchase-image')}</div>
      <div><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.description || 'Описание пока не добавлено.')}</p><div class="meta-row"><span>${escapeHtml(SLOT_LABELS[item.slot] || item.slot)}</span><span>${escapeHtml(STATUS_LABELS[item.rarity] || item.rarity)}</span><span>Уровень ${item.requiredLevel}+</span></div></div>
      <div class="balance-preview"><span>Сейчас <strong>${before} ⭐</strong></span><span class="balance-arrow">→</span><span>После покупки <strong>${after} ⭐</strong></span></div>
      <p class="card-subtitle">Артефакт навсегда останется в инвентаре. Его можно будет надеть на экране персонажа.</p>
      <div class="dialog-form-actions"><button class="btn btn-ghost" type="button" data-purchase-cancel>Отмена</button><button class="btn btn-primary" type="button" data-confirm-artifact-purchase>Купить за ${item.priceStars} ⭐</button></div>
    </div>`,
    onOpen(wrapper, close) {
      wrapper.querySelector('[data-purchase-cancel]').addEventListener('click', close);
      const button = wrapper.querySelector('[data-confirm-artifact-purchase]');
      button.addEventListener('click', async () => {
        await withBusyButton(button, async () => {
          try {
            await api(`/artifacts/${item.id}/purchase`, { method: 'POST', idempotent: true });
            close();
            toast('Артефакт добавлен в инвентарь.');
            await refreshChildApplication();
          } catch (error) {
            toast(error.message, 'error');
          }
        }, 'Покупаем…');
      });
    },
  });
}

function childOrderCard(order) {
  const title = order.itemSnapshot?.title || 'Семейная награда';
  const statusText = order.status === 'REQUESTED' ? 'Взрослый ещё не отметил выдачу.' : order.status === 'FULFILLED' ? 'Награда выдана.' : 'Заказ отменён, звёзды возвращены.';
  return `<article class="card order-card">
    <div class="card-head"><div class="card-icon">📦</div><div style="flex:1"><h3 class="card-title">${escapeHtml(title)}</h3><div class="card-subtitle">Заказ от ${formatDate(order.createdAt, true)}</div></div>${statusChip(order.status)}</div>
    <p>${escapeHtml(statusText)}</p>
    <div class="meta-row"><span class="reward star">${order.priceStars} ⭐</span>${order.fulfillmentComment ? `<span>Комментарий: ${escapeHtml(order.fulfillmentComment)}</span>` : ''}${order.cancelReason ? `<span>Причина: ${escapeHtml(order.cancelReason)}</span>` : ''}</div>
  </article>`;
}

SCREENS['CHILD:store'] = async function renderChildStore(screen) {
  const [items, artifacts, orders, character] = await Promise.all([
    api('/store/items'),
    api('/artifacts'),
    apiItems('/store/orders'),
    api(`/children/${APP.activeChildId}/character`),
  ]);
  const tab = APP.childStoreTab || 'rewards';
  const validFilters = tab === 'rewards' ? ['all', 'available', 'ordered'] : tab === 'artifacts' ? ['all', 'available', 'owned'] : ['all', 'requested', 'completed'];
  if (!validFilters.includes(APP.childStoreFilter)) APP.childStoreFilter = 'all';
  const filter = APP.childStoreFilter;
  const balance = Number(APP.bootstrap.progress.stars || 0);
  const level = Number(character.level || APP.bootstrap.progress.level || 1);

  let content = '';
  if (tab === 'rewards') {
    const visibleItems = items.filter(item => {
      const inStock = item.stockMode === 'UNLIMITED' || Number(item.stockQuantity || 0) > 0;
      if (filter === 'available') return item.canAfford && inStock && !item.alreadyOrdered;
      if (filter === 'ordered') return item.alreadyOrdered;
      return true;
    });
    content = visibleItems.length ? `<div class="grid grid-3 store-grid">${visibleItems.map(item => {
      const inStock = item.stockMode === 'UNLIMITED' || Number(item.stockQuantity || 0) > 0;
      const canBuy = item.canAfford && inStock && !item.alreadyOrdered;
      const buttonText = item.alreadyOrdered ? 'Уже ждёт выдачи' : !inStock ? 'Закончилась' : !item.canAfford ? `Нужно ещё ${item.priceStars - balance} ⭐` : 'Купить';
      return `<article class="card store-item-card">${rewardImage(item)}<div class="card-head" style="margin-top:12px"><div style="flex:1"><h2 class="card-title">${escapeHtml(item.title)}</h2><div class="card-subtitle">${escapeHtml(item.description || 'Семейная награда')}</div></div>${item.alreadyOrdered ? '<span class="status" data-status="REQUESTED">Заказано</span>' : ''}</div><div class="meta-row store-meta"><span class="reward star">${item.priceStars} ⭐</span><span>${item.stockMode === 'UNLIMITED' ? 'без ограничения' : `осталось: ${item.stockQuantity}`}</span>${item.canAfford ? '<span class="status" data-status="ACTIVE">Звёзд хватает</span>' : '<span class="status" data-status="RETURNED">Пока не хватает</span>'}</div><div class="card-actions"><button class="btn btn-primary" type="button" data-buy-reward="${attr(item.id)}" ${canBuy ? '' : 'disabled'}>${escapeHtml(buttonText)}</button></div></article>`;
    }).join('')}</div>` : emptyState('🎁', 'Наград в этой группе нет', filter === 'available' ? 'Накопи звёзды или дождись новых наград.' : 'Взрослый пока не добавил семейные награды.');
  } else if (tab === 'artifacts') {
    const visibleArtifacts = artifacts.filter(item => {
      if (filter === 'available') return !item.owned && item.availableByLevel && balance >= item.priceStars;
      if (filter === 'owned') return item.owned;
      return true;
    });
    content = visibleArtifacts.length ? `<div class="grid grid-3 store-grid">${visibleArtifacts.map(item => {
      const canBuy = !item.owned && item.availableByLevel && balance >= item.priceStars;
      const buyText = item.owned ? 'В инвентаре' : !item.availableByLevel ? `Нужен уровень ${item.requiredLevel}` : balance < item.priceStars ? `Нужно ещё ${item.priceStars - balance} ⭐` : 'Купить';
      return `<article class="card artifact-card rarity-${attr(item.rarity.toLowerCase())}">${artifactImage(item)}<div class="card-head" style="margin-top:12px"><div style="flex:1"><h2 class="card-title">${escapeHtml(item.title)}</h2><div class="card-subtitle">${escapeHtml(SLOT_LABELS[item.slot] || item.slot)} · ${escapeHtml(STATUS_LABELS[item.rarity] || item.rarity)}</div></div>${item.equippedSlot ? '<span class="status" data-status="ACTIVE">Надето</span>' : item.owned ? '<span class="status" data-status="ACTIVE">Куплено</span>' : ''}</div><p class="card-body">${escapeHtml(item.description || '')}</p><div class="meta-row store-meta"><span class="reward star">${item.priceStars} ⭐</span><span>уровень ${item.requiredLevel}+</span>${!item.availableByLevel ? '<span class="status" data-status="RETURNED">Уровень пока мал</span>' : ''}</div><div class="card-actions"><button class="btn btn-ghost" type="button" data-preview-store-artifact="${attr(item.id)}">Примерить</button>${item.owned ? item.equippedSlot ? `<button class="btn btn-ghost" type="button" data-store-unequip="${attr(item.id)}">Снять</button>` : `<button class="btn btn-primary" type="button" data-store-equip="${attr(item.id)}" ${item.availableByLevel ? '' : 'disabled'}>Надеть</button>` : `<button class="btn btn-primary" type="button" data-buy-artifact="${attr(item.id)}" ${canBuy ? '' : 'disabled'}>${escapeHtml(buyText)}</button>`}</div></article>`;
    }).join('')}</div>` : emptyState('✨', 'Артефактов в этой группе нет', filter === 'owned' ? 'Купленные предметы появятся здесь.' : 'Взрослый пока не добавил артефакты.');
  } else {
    const visibleOrders = orders.filter(order => {
      if (filter === 'requested') return order.status === 'REQUESTED';
      if (filter === 'completed') return ['FULFILLED', 'CANCELLED'].includes(order.status);
      return true;
    });
    content = visibleOrders.length ? `<div class="grid grid-2">${visibleOrders.map(childOrderCard).join('')}</div>` : emptyState('📦', 'Заказов в этой группе нет', 'После покупки реальной награды здесь появится её статус.');
  }

  const filterButtons = tab === 'rewards'
    ? [['all','Все'],['available','Доступно'],['ordered','Уже заказано']]
    : tab === 'artifacts'
      ? [['all','Все'],['available','Можно купить'],['owned','В инвентаре']]
      : [['all','Все'],['requested','Ждут выдачи'],['completed','Завершённые']];

  screen.innerHTML = `
    ${pageHeader('Магазин', 'Реальные награды и цифровые артефакты покупаются за звёзды.')}
    <section class="store-balance panel panel-pad"><div><span>Твой баланс</span><strong>${balance} ⭐</strong></div><div><span>Уровень персонажа</span><strong>${level}</strong></div><p>Покупки не уменьшают XP. Реальную награду выдаёт взрослый, артефакт сразу попадает в инвентарь.</p></section>
    <div class="store-controls">
      <div class="segmented store-tabs" role="tablist"><button type="button" class="${tab === 'rewards' ? 'active' : ''}" data-child-store-tab="rewards">Награды</button><button type="button" class="${tab === 'artifacts' ? 'active' : ''}" data-child-store-tab="artifacts">Артефакты</button><button type="button" class="${tab === 'orders' ? 'active' : ''}" data-child-store-tab="orders">Мои заказы</button></div>
      <div class="segmented store-filters" aria-label="Фильтр магазина">${filterButtons.map(([value, label]) => `<button type="button" class="${filter === value ? 'active' : ''}" data-child-store-filter="${value}">${escapeHtml(label)}</button>`).join('')}</div>
    </div>
    ${content}`;

  screen.querySelectorAll('[data-child-store-tab]').forEach(button => button.addEventListener('click', () => { APP.childStoreTab = button.dataset.childStoreTab; APP.childStoreFilter = 'all'; renderCurrentScreen(); }));
  screen.querySelectorAll('[data-child-store-filter]').forEach(button => button.addEventListener('click', () => { APP.childStoreFilter = button.dataset.childStoreFilter; renderCurrentScreen(); }));
  screen.querySelectorAll('[data-buy-reward]').forEach(button => button.addEventListener('click', () => { const item = items.find(value => value.id === button.dataset.buyReward); if (item) openRewardPurchase(item); }));
  screen.querySelectorAll('[data-buy-artifact]').forEach(button => button.addEventListener('click', () => { const item = artifacts.find(value => value.id === button.dataset.buyArtifact); if (item) openArtifactPurchase(item); }));
  screen.querySelectorAll('[data-preview-store-artifact]').forEach(button => button.addEventListener('click', () => { const item = artifacts.find(value => value.id === button.dataset.previewStoreArtifact); if (item) openArtifactPreview(item, character, { allowPurchase: true }); }));
  screen.querySelectorAll('[data-store-equip]').forEach(button => button.addEventListener('click', async () => { try { await equipChildArtifact(button.dataset.storeEquip, button); } catch (error) { toast(error.message, 'error'); } }));
  screen.querySelectorAll('[data-store-unequip]').forEach(button => button.addEventListener('click', async () => { try { await unequipChildArtifact(button.dataset.storeUnequip, button); } catch (error) { toast(error.message, 'error'); } }));
};

// --- Child family rules ----------------------------------------------------------

const RESET_SCOPE_LABELS = {
  NONE: 'без сброса прогресса',
  CURRENT_STEP: 'сброс текущей ступени',
  SELECTED_GOAL: 'сброс выбранной цели',
  SELECTED_SKILL: 'сброс выбранного скилла',
  ALL_SKILLS: 'сброс всех скиллов',
};

function ruleCurrentlyActive(rule) {
  const today = familyTodayIso();
  return rule.status === 'ACTIVE' && (!rule.activeFrom || rule.activeFrom <= today) && (!rule.activeUntil || today <= rule.activeUntil) && !rule.archivedAt;
}

function childRuleConsequences(rule) {
  const parts = [];
  if (Number(rule.xpPenalty || 0)) parts.push(`−${rule.xpPenalty} XP`);
  if (Number(rule.starsPenalty || 0)) parts.push(`−${rule.starsPenalty} ⭐`);
  if (rule.resetStreak) parts.push('сброс серии дней');
  if (rule.resetScope && rule.resetScope !== 'NONE') parts.push(RESET_SCOPE_LABELS[rule.resetScope] || rule.resetScope);
  return parts.length ? parts.join(' · ') : 'Последствия не настроены';
}

function violationCard(violation, rules) {
  const rule = rules.find(item => item.id === violation.ruleId) || violation.ruleSnapshot || {};
  const title = rule.title || 'Семейное правило';
  const isParentRequest = violation.targetRole === 'PARENT';
  const text = violation.description || violation.comment || 'Описание не добавлено.';
  const xpValue = isParentRequest
    ? Number(violation.actualXpDelta ?? (violation.status === 'APPROVED' ? violation.possibleXp : 0))
    : Number(violation.actualXpDelta || 0);
  const starsValue = Number(violation.actualStarsDelta || 0);
  return `<article class="card violation-card">
    <div class="card-head"><div class="card-icon">${isParentRequest ? '🙋' : '📜'}</div><div style="flex:1"><h3 class="card-title">${escapeHtml(title)}</h3><div class="card-subtitle">${isParentRequest ? 'Запрос о правиле для взрослого' : 'Применено правило для ребёнка'} · ${formatDate(violation.occurredAt || violation.createdAt, true)}</div></div>${statusChip(violation.status)}</div>
    <p class="card-body">${escapeHtml(text)}</p>
    <div class="meta-row">${isParentRequest ? `<span class="reward">Возможное начисление: +${Number(violation.possibleXp || rule.xpCompensation || 0)} XP</span>` : ''}${xpValue ? `<span class="reward">${xpValue > 0 ? '+' : ''}${xpValue} XP</span>` : ''}${starsValue ? `<span class="reward star">${starsValue > 0 ? '+' : ''}${starsValue} ⭐</span>` : ''}${violation.resetScope && violation.resetScope !== 'NONE' ? `<span>${escapeHtml(RESET_SCOPE_LABELS[violation.resetScope] || violation.resetScope)}</span>` : ''}</div>
    ${violation.decisionComment ? `<div class="decision-note"><strong>Комментарий взрослого:</strong> ${escapeHtml(violation.decisionComment)}</div>` : ''}
    ${violation.files?.length ? `<div class="file-gallery">${violation.files.map(file => `<div>${filePreview(file)}<small>${escapeHtml(file.originalName)}</small></div>`).join('')}</div>` : ''}
    ${isParentRequest && violation.status === 'PENDING' ? `<div class="card-actions"><button class="btn btn-ghost" type="button" data-withdraw-violation="${attr(violation.id)}">Отозвать запрос</button></div>` : ''}
  </article>`;
}

function openParentRuleRequest(rule) {
  let queue = null;
  openDialog({
    title: 'Сообщить о нарушении правила',
    wide: true,
    body: `<form class="form" id="parent-rule-request-form">
      <section class="panel panel-pad"><div class="card-head"><div class="card-icon">📖</div><div><h3 class="card-title">${escapeHtml(rule.title)}</h3><p>${escapeHtml(rule.description)}</p></div></div><div class="meta-row"><span class="reward">После подтверждения: +${rule.xpCompensation} XP</span></div></section>
      <div class="field"><label for="parent-rule-occurred">Дата и время</label><input class="input" id="parent-rule-occurred" type="datetime-local" name="occurredAt" value="${localDateTimeInput()}" max="${localDateTimeInput()}" required></div>
      <div class="field"><label for="parent-rule-description">Что произошло</label><textarea class="textarea" id="parent-rule-description" name="description" maxlength="1000" required placeholder="Опиши ситуацию своими словами"></textarea><small>Запрос не начисляет XP сразу. Сначала взрослый его рассматривает.</small></div>
      ${rule.allowFiles !== false ? `<div class="field file-drop"><span class="field-label">Файлы, необязательно</span><label class="btn btn-ghost">📎 Выбрать файл<input class="sr-only" type="file" data-rule-file-input multiple accept="image/jpeg,image/png,image/webp,image/heic,application/pdf,text/plain,audio/mpeg,audio/mp4,audio/webm"></label><small>До 3 файлов и 15 МБ суммарно.</small><div class="upload-file-list" data-rule-file-queue></div></div>` : '<p class="card-subtitle">Для этого правила файлы не разрешены.</p>'}
      <div class="dialog-form-actions"><button class="btn btn-primary" type="submit">Отправить запрос</button></div>
    </form>`,
    onOpen(wrapper, close) {
      const form = wrapper.querySelector('#parent-rule-request-form');
      if (rule.allowFiles !== false) {
        queue = createFileQueue(wrapper, {
          inputSelector: '[data-rule-file-input]',
          listSelector: '[data-rule-file-queue]',
          maxFiles: 3,
          maxTotalBytes: 15 * 1024 * 1024,
        });
        queue.render();
      }
      form.addEventListener('submit', async event => {
        event.preventDefault();
        const button = form.querySelector('[type="submit"]');
        await withBusyButton(button, async () => {
          try {
            const values = formValues(form);
            const occurredAt = new Date(values.occurredAt);
            if (Number.isNaN(occurredAt.getTime())) {
              showFormErrors(form, { fieldErrors: { occurredAt: 'Укажите дату и время' } });
              return;
            }
            const fileIds = queue ? await queue.uploadAll('RULE_VIOLATION_EVIDENCE') : [];
            await api(`/rules/${rule.id}/parent-violation-requests`, {
              method: 'POST',
              body: { occurredAt: occurredAt.toISOString(), description: values.description, fileIds },
              idempotent: true,
            });
            close();
            toast('Запрос отправлен взрослому.');
            APP.childRulesTab = 'parent';
            await refreshChildApplication();
          } catch (error) {
            showFormErrors(form, error);
          }
        }, 'Отправляем…');
      });
    },
  });
}

SCREENS['CHILD:rules'] = async function renderChildRules(screen) {
  const [rules, violations] = await Promise.all([api('/rules'), apiItems('/rule-violations')]);
  const tab = APP.childRulesTab || 'child';
  const childRules = rules.filter(rule => rule.targetRole === 'CHILD');
  const parentRules = rules.filter(rule => rule.targetRole === 'PARENT');
  const pendingRequests = violations.filter(item => item.targetRole === 'PARENT' && item.status === 'PENDING');
  let content = '';

  if (tab === 'child') {
    content = childRules.length ? `<div class="grid grid-2">${childRules.map(rule => `<article class="card rule-card ${ruleCurrentlyActive(rule) ? 'active-rule' : ''}"><div class="card-head"><div class="card-icon">🧩</div><div style="flex:1"><h2 class="card-title">${escapeHtml(rule.title)}</h2><div class="card-subtitle">Для ребёнка · ${rule.activeFrom ? `с ${formatDate(rule.activeFrom)}` : ''}${rule.activeUntil ? ` до ${formatDate(rule.activeUntil)}` : ''}</div></div>${statusChip(rule.status)}</div><p class="card-body">${escapeHtml(rule.description)}</p><div class="rule-criterion"><strong>Как понять:</strong> ${escapeHtml(rule.criterion)}</div>${rule.examples ? `<div class="rule-examples"><strong>Примеры:</strong> ${escapeHtml(rule.examples)}</div>` : ''}<div class="consequence-box"><strong>Если правило подтверждённо нарушено</strong><p>${escapeHtml(childRuleConsequences(rule))}</p></div><div class="meta-row"><span>Применений за 30 дней: ${rule.applicationsLast30Days}</span></div></article>`).join('')}</div>` : emptyState('📖', 'Правил для ребёнка пока нет', 'Когда взрослый добавит правило, оно появится здесь.');
  } else if (tab === 'parent') {
    const rulesHtml = parentRules.length ? `<div class="grid grid-2">${parentRules.map(rule => `<article class="card rule-card ${ruleCurrentlyActive(rule) ? 'active-rule' : ''}"><div class="card-head"><div class="card-icon">🤝</div><div style="flex:1"><h2 class="card-title">${escapeHtml(rule.title)}</h2><div class="card-subtitle">Правило для взрослого</div></div>${statusChip(rule.status)}</div><p class="card-body">${escapeHtml(rule.description)}</p><div class="rule-criterion"><strong>Как понять:</strong> ${escapeHtml(rule.criterion)}</div><div class="consequence-box positive"><strong>После подтверждения</strong><p>Ребёнку начисляется +${rule.xpCompensation} XP.</p></div><div class="card-actions"><button class="btn btn-primary" type="button" data-request-parent-rule="${attr(rule.id)}" ${ruleCurrentlyActive(rule) ? '' : 'disabled'}>Сообщить о нарушении</button></div></article>`).join('')}</div>` : emptyState('🤝', 'Правил для взрослого пока нет', 'Когда взрослый добавит такое правило, здесь можно будет отправить запрос.');
    const pendingHtml = pendingRequests.length ? `<section style="margin-top:22px"><div class="section-heading"><div><h2>Ожидают решения</h2><p>Запрос можно отозвать, пока взрослый его не рассмотрел.</p></div></div><div class="grid grid-2">${pendingRequests.map(item => violationCard(item, rules)).join('')}</div></section>` : '';
    content = `${rulesHtml}${pendingHtml}`;
  } else {
    content = violations.length ? `<div class="grid grid-2">${violations.map(item => violationCard(item, rules)).join('')}</div>` : emptyState('🕰️', 'История пока пуста', 'Запросы, решения, штрафы и поощрения появятся здесь.');
  }

  screen.innerHTML = `
    ${pageHeader('Правила', 'Согласованные семейные правила, понятные последствия и запросы взрослому.')}
    <section class="rules-intro panel panel-pad"><div class="card-icon">🛡️</div><div><strong>Важно</strong><p>Невыполненное задание само по себе не создаёт штраф. Последствия возникают только через заранее созданное семейное правило.</p></div></section>
    <div class="segmented rules-tabs" role="tablist"><button type="button" class="${tab === 'child' ? 'active' : ''}" data-child-rules-tab="child">Для меня · ${childRules.length}</button><button type="button" class="${tab === 'parent' ? 'active' : ''}" data-child-rules-tab="parent">Для взрослого · ${parentRules.length}${pendingRequests.length ? ` (${pendingRequests.length})` : ''}</button><button type="button" class="${tab === 'history' ? 'active' : ''}" data-child-rules-tab="history">История · ${violations.length}</button></div>
    ${content}`;

  screen.querySelectorAll('[data-child-rules-tab]').forEach(button => button.addEventListener('click', () => { APP.childRulesTab = button.dataset.childRulesTab; renderCurrentScreen(); }));
  screen.querySelectorAll('[data-request-parent-rule]').forEach(button => button.addEventListener('click', () => { const rule = parentRules.find(item => item.id === button.dataset.requestParentRule); if (rule) openParentRuleRequest(rule); }));
  screen.querySelectorAll('[data-withdraw-violation]').forEach(button => button.addEventListener('click', async () => {
    if (!await confirmDialog('Отозвать запрос', 'Взрослый больше не сможет принять решение по этому запросу.', 'Отозвать')) return;
    try {
      await withBusyButton(button, async () => {
        await api(`/rule-violations/${button.dataset.withdrawViolation}/withdraw`, { method: 'POST', idempotent: true });
        toast('Запрос отозван.');
        await renderCurrentScreen();
      }, 'Отзываем…');
    } catch (error) { toast(error.message, 'error'); }
  }));
};

// --- Child journey / progress ----------------------------------------------------

const ACHIEVEMENT_ICONS = {
  FIRST_APPROVED_STEP: '👣',
  FIRST_100_XP: '💯',
  FIRST_SKILL_LEVEL: '🌱',
  FIVE_GOALS: '🏆',
  FIRST_PURCHASE: '💎',
};

function childEventDescription(event, lookups) {
  const payload = event.payload || {};
  const assignment = lookups.assignments.get(payload.assignmentId);
  const goal = lookups.goals.get(payload.goalId);
  const order = lookups.orders.get(payload.orderId);
  const rule = lookups.rules.get(payload.ruleId);
  const artifact = lookups.artifacts.get(payload.artifactId);
  if (assignment) return `${assignment.title}${payload.xpDelta || payload.starsDelta ? ` · ${Number(payload.xpDelta || 0) >= 0 ? '+' : ''}${Number(payload.xpDelta || 0)} XP · ${Number(payload.starsDelta || 0) >= 0 ? '+' : ''}${Number(payload.starsDelta || 0)} ⭐` : ''}`;
  if (goal) return goal.name;
  if (order) return order.itemSnapshot?.title || 'Семейная награда';
  if (rule) return rule.title;
  if (artifact) return artifact.title;
  if (event.type === 'PROGRESS_UPDATED') {
    const xp = Number(payload.xpDelta || 0);
    const stars = Number(payload.starsDelta || 0);
    return `${xp ? `${xp > 0 ? '+' : ''}${xp} XP` : ''}${xp && stars ? ' · ' : ''}${stars ? `${stars > 0 ? '+' : ''}${stars} ⭐` : ''}` || 'Обновлён прогресс';
  }
  if (event.type === 'ACHIEVEMENT_UNLOCKED') return payload.title || 'Новое достижение';
  if (event.type === 'SKILL_LEVEL_CHANGED') return `${SKILL_ICONS[payload.skillKey] || '🌱'} Уровень ${payload.fromLevel ?? '—'} → ${payload.toLevel ?? '—'}`;
  if (event.type === 'CHARACTER_LEVEL_CHANGED') return `Уровень ${payload.fromLevel ?? '—'} → ${payload.toLevel ?? '—'}`;
  return 'Изменение сохранено в истории';
}

function journeyRuleSummary(violation, rules) {
  const rule = rules.find(item => item.id === violation.ruleId) || violation.ruleSnapshot || {};
  const isParent = violation.targetRole === 'PARENT';
  return `<article class="journey-list-item"><div class="journey-list-icon">${isParent ? '🤝' : '📜'}</div><div><strong>${escapeHtml(rule.title || 'Семейное правило')}</strong><p>${escapeHtml(violation.description || violation.comment || '')}</p><div class="meta-row">${statusChip(violation.status)}<span>${formatDate(violation.occurredAt || violation.createdAt, true)}</span>${violation.actualXpDelta ? `<span>${Number(violation.actualXpDelta) > 0 ? '+' : ''}${violation.actualXpDelta} XP</span>` : ''}${violation.actualStarsDelta ? `<span>${Number(violation.actualStarsDelta) > 0 ? '+' : ''}${violation.actualStarsDelta} ⭐</span>` : ''}</div></div></article>`;
}

SCREENS['CHILD:path'] = async function renderChildPath(screen) {
  const today = familyTodayIso();
  APP.childPathDays ||= 30;
  if (APP.childPathDays !== 'CUSTOM') {
    const days = Number(APP.childPathDays || 30);
    APP.childPathTo = today;
    APP.childPathFrom = shiftIsoDate(today, -(days - 1));
  } else {
    APP.childPathTo ||= today;
    APP.childPathFrom ||= shiftIsoDate(today, -29);
  }
  const from = APP.childPathFrom;
  const to = APP.childPathTo;
  const query = `dateFrom=${encodeURIComponent(from)}&dateTo=${encodeURIComponent(to)}`;
  const [dashboard, achievements, events, assignments, goals, orders, violations, rules, artifacts] = await Promise.all([
    api(`/children/${APP.activeChildId}/progress?${query}`),
    apiItems(`/children/${APP.activeChildId}/achievements`),
    apiItems(`/children/${APP.activeChildId}/events?${query}`),
    apiItems(`/assignments?${query}`),
    apiItems(`/children/${APP.activeChildId}/goals?status=COMPLETED`),
    apiItems('/store/orders'),
    apiItems('/rule-violations'),
    api('/rules'),
    api('/artifacts'),
  ]);
  const approvedAssignments = assignments.filter(item => item.status === 'APPROVED').sort((a, b) => String(b.approvedAt || b.updatedAt || b.dueDate).localeCompare(String(a.approvedAt || a.updatedAt || a.dueDate)));
  const periodOrders = orders.filter(item => item.createdAt?.slice(0, 10) >= from && item.createdAt?.slice(0, 10) <= to);
  const periodViolations = violations.filter(item => item.createdAt?.slice(0, 10) >= from && item.createdAt?.slice(0, 10) <= to);
  const lookup = {
    assignments: new Map(assignments.map(item => [item.id, item])),
    goals: new Map(goals.map(item => [item.id, item])),
    orders: new Map(orders.map(item => [item.id, item])),
    rules: new Map(rules.map(item => [item.id, item])),
    artifacts: new Map(artifacts.map(item => [item.id, item])),
  };
  const level = dashboard.progress;

  screen.innerHTML = `
    ${pageHeader('Мой путь', 'Твой собственный прогресс без сравнений и рейтингов.')}
    <section class="path-filter panel panel-pad">
      <div class="segmented path-presets" aria-label="Период истории">${[7,14,30].map(days => `<button type="button" class="${Number(APP.childPathDays) === days ? 'active' : ''}" data-path-days="${days}">${days} дней</button>`).join('')}<button type="button" class="${APP.childPathDays === 'CUSTOM' ? 'active' : ''}" data-path-days="CUSTOM">Свой период</button></div>
      <form class="path-date-form" id="path-date-form"><div class="field"><label for="path-from">С</label><input class="input" id="path-from" type="date" name="from" value="${attr(from)}" max="${attr(to)}"></div><div class="field"><label for="path-to">По</label><input class="input" id="path-to" type="date" name="to" value="${attr(to)}" min="${attr(from)}" max="${attr(today)}"></div><button class="btn btn-ghost" type="submit">Показать</button></form>
    </section>
    <section class="panel path-level-hero">
      <div class="path-character"><img src="/assets/murzala-portrait.png" alt="Мурзала"></div>
      <div class="path-level-copy"><span class="eyebrow">Общий уровень</span><h2>Уровень ${level.level}</h2><p>${level.xp} XP${level.nextMin ? ` · до следующего уровня ${Math.max(0, level.nextMin - level.xp)} XP` : ' · максимальный уровень'}</p>${progressBar(level.percent, 'Прогресс общего уровня')}<div class="meta-row path-earned"><span class="reward">За период: +${dashboard.earned.xp} XP</span><span class="reward star">За период: +${dashboard.earned.stars} ⭐</span>${dashboard.spentOrPenalized.xp ? `<span class="status" data-status="RETURNED">Списано: ${dashboard.spentOrPenalized.xp} XP</span>` : ''}${dashboard.spentOrPenalized.stars ? `<span class="status" data-status="RETURNED">Списано: ${dashboard.spentOrPenalized.stars} ⭐</span>` : ''}</div></div>
    </section>
    <div class="grid grid-4 path-stats">
      <div class="stat-card"><div class="stat-label">Текущий XP</div><div class="stat-value">${level.xp}</div><div class="stat-sub">Уровень ${level.level}</div></div>
      <div class="stat-card"><div class="stat-label">Баланс звёзд</div><div class="stat-value">${level.stars} ⭐</div><div class="stat-sub">Покупки за период: ${periodOrders.length}</div></div>
      <div class="stat-card"><div class="stat-label">Серия дней</div><div class="stat-value">${dashboard.streak.current} 🔥</div><div class="stat-sub">Максимум: ${dashboard.streak.max}</div></div>
      <div class="stat-card"><div class="stat-label">Завершённые цели</div><div class="stat-value">${dashboard.completedGoals}</div><div class="stat-sub">Артефактов: ${dashboard.ownedArtifacts}</div></div>
    </div>
    <section class="journey-section"><div class="section-heading"><div><h2>Шесть направлений</h2><p>Уровень скилла зависит от завершённых целей, а не от суммы XP.</p></div><button class="btn btn-ghost" type="button" data-path-open-map>Открыть карту</button></div><div class="grid grid-3">${dashboard.skills.map(skill => `<article class="card journey-skill-card"><div class="card-head"><div class="card-icon">${skill.icon || SKILL_ICONS[skill.key] || '🌱'}</div><div><h3 class="card-title">${escapeHtml(skill.shortName || skill.displayName)}</h3><div class="card-subtitle">Уровень ${skill.currentLevel} · ${escapeHtml(skill.levelName || '')}</div></div></div><div class="meta-row" style="margin-top:12px"><span>${skill.completedGoals} завершённых целей</span><span>${skill.activeGoals} в работе</span></div><div style="margin-top:10px">${progressBar(skill.currentLevel / 5 * 100, skill.shortName || skill.displayName)}</div></article>`).join('')}</div></section>
    <div class="journey-columns">
      <section class="panel panel-pad"><div class="section-heading"><div><h2>Достижения</h2><p>Открываются один раз и не меняют баланс.</p></div></div>${achievements.length ? `<div class="achievement-grid">${achievements.map(item => `<article class="achievement-card"><span>${ACHIEVEMENT_ICONS[item.key] || '🏅'}</span><div><strong>${escapeHtml(item.title)}</strong><small>${formatDate(item.unlockedAt)}</small></div></article>`).join('')}</div>` : emptyState('🏅', 'Достижения ещё впереди', 'Первое появится после подтверждённого шага.')}</section>
      <section class="panel panel-pad"><div class="section-heading"><div><h2>Подтверждённые шаги</h2><p>За выбранный период.</p></div></div>${approvedAssignments.length ? `<div class="journey-list">${approvedAssignments.slice(0, 8).map(item => `<button class="journey-list-item interactive" type="button" data-path-assignment="${attr(item.id)}"><div class="journey-list-icon">${item.skill?.icon || SKILL_ICONS[item.skillKey] || '✓'}</div><div><strong>${escapeHtml(item.title)}</strong><p>${formatDate(item.approvedAt || item.updatedAt || item.dueDate, Boolean(item.approvedAt || item.updatedAt))}</p><div class="meta-row">${rewardPills(item.xpReward, item.starsReward)}</div></div></button>`).join('')}</div>` : '<p class="card-subtitle">В выбранном периоде нет подтверждённых заданий.</p>'}</section>
    </div>
    <div class="journey-columns">
      <section class="panel panel-pad"><div class="section-heading"><div><h2>Завершённые цели</h2><p>Лестницы, которые уже пройдены.</p></div></div>${goals.length ? `<div class="journey-list">${goals.slice(0, 8).map(goal => { const skill = dashboard.skills.find(item => item.key === goal.skillKey); return `<article class="journey-list-item"><div class="journey-list-icon">${skill?.icon || SKILL_ICONS[goal.skillKey] || '🏁'}</div><div><strong>${escapeHtml(goal.name)}</strong><p>${escapeHtml(goal.ladderName || '')}</p><div class="meta-row"><span>${goal.progress?.completedSteps || 0}/${goal.progress?.totalSteps || 0} ступеней</span><span>${formatDate(goal.completedAt)}</span></div></div></article>`; }).join('')}</div>` : '<p class="card-subtitle">Завершённых целей пока нет.</p>'}</section>
      <section class="panel panel-pad"><div class="section-heading"><div><h2>Покупки и заказы</h2><p>Статусы реальных наград за выбранный период.</p></div><button class="btn btn-ghost" type="button" data-path-open-store>Открыть магазин</button></div>${periodOrders.length ? `<div class="journey-list">${periodOrders.slice(0, 8).map(order => `<article class="journey-list-item"><div class="journey-list-icon">📦</div><div><strong>${escapeHtml(order.itemSnapshot?.title || 'Награда')}</strong><p>${formatDate(order.createdAt, true)}</p><div class="meta-row">${statusChip(order.status)}<span>${order.priceStars} ⭐</span></div></div></article>`).join('')}</div>` : '<p class="card-subtitle">В этом периоде заказов не было.</p>'}</section>
    </div>
    <section class="panel panel-pad journey-section"><div class="section-heading"><div><h2>Правила: поощрения и последствия</h2><p>Только подтверждённые события за выбранный период.</p></div><button class="btn btn-ghost" type="button" data-path-open-rules>Открыть правила</button></div>${periodViolations.length ? `<div class="journey-list">${periodViolations.slice(0, 10).map(item => journeyRuleSummary(item, rules)).join('')}</div>` : '<p class="card-subtitle">В выбранном периоде событий по правилам нет.</p>'}</section>
    <section class="panel panel-pad journey-section"><div class="section-heading"><div><h2>История событий</h2><p>${formatDate(from)} — ${formatDate(to)}</p></div></div>${events.length ? `<div class="timeline">${events.map(event => `<article class="timeline-item"><span class="timeline-dot"></span><div><strong>${escapeHtml(event.title)}</strong><p>${escapeHtml(childEventDescription(event, lookup))}</p><small>${formatDate(event.occurredAt, true)}</small></div></article>`).join('')}</div>` : emptyState('🕰️', 'История за период пуста', 'Выберите другой диапазон или сделайте следующий шаг.')}</section>`;

  screen.querySelectorAll('[data-path-days]').forEach(button => button.addEventListener('click', () => {
    APP.childPathDays = button.dataset.pathDays === 'CUSTOM' ? 'CUSTOM' : Number(button.dataset.pathDays);
    renderCurrentScreen();
  }));
  screen.querySelector('#path-date-form').addEventListener('submit', event => {
    event.preventDefault();
    const values = formValues(event.currentTarget);
    if (!values.from || !values.to || values.from > values.to) {
      showFormErrors(event.currentTarget, { fieldErrors: { from: 'Начало периода должно быть не позже окончания' } });
      return;
    }
    const days = Math.round((new Date(`${values.to}T12:00:00Z`) - new Date(`${values.from}T12:00:00Z`)) / 86_400_000);
    if (days > 366) {
      showFormErrors(event.currentTarget, { fieldErrors: { from: 'Период не может быть больше 366 дней' } });
      return;
    }
    APP.childPathDays = 'CUSTOM';
    APP.childPathFrom = values.from;
    APP.childPathTo = values.to;
    renderCurrentScreen();
  });
  screen.querySelector('[data-path-open-map]')?.addEventListener('click', () => navigate('map'));
  screen.querySelector('[data-path-open-store]')?.addEventListener('click', () => navigate('store'));
  screen.querySelector('[data-path-open-rules]')?.addEventListener('click', () => navigate('rules'));
  screen.querySelectorAll('[data-path-assignment]').forEach(button => button.addEventListener('click', () => openChildAssignment(button.dataset.pathAssignment)));
};

// --- Frontend bootstrap ----------------------------------------------------------

function initialAuthTab() {
  const path = location.pathname.toLowerCase();
  if (path.includes('register')) return 'register';
  if (path.includes('child-login') || location.hash.includes('/child/')) return 'child';
  return 'parent';
}

async function initializeApp() {
  bindGlobalHandlers();
  const setupToken = new URLSearchParams(location.search).get('setupToken');
  if (setupToken) {
    renderPasswordSetup(setupToken);
    return;
  }
  if (!APP.token) {
    renderAuth(initialAuthTab());
    return;
  }

  appRoot.innerHTML = `<main class="startup-screen"><div class="startup-card" aria-busy="true"><img src="/assets/murzala-portrait.png" alt="Мурзала"><h1>Открываем следующий шаг…</h1><p>Загружаем профиль, задания и прогресс.</p><div class="startup-loader"><span></span></div></div></main>`;
  try {
    await loadSession();
    const roleSegment = APP.session.role === 'PARENT' ? 'parent' : 'child';
    const allowedRoutes = NAV[APP.session.role].map(([route]) => route);
    let route = parseRoute();
    if (!allowedRoutes.includes(route)) route = routeForDefault(APP.session.role);
    const expectedHash = `#/${roleSegment}/${route}`;
    if (location.hash !== expectedHash) history.replaceState(null, '', `${location.pathname}${location.search}${expectedHash}`);
    APP.route = route;
    renderShell();
  } catch (error) {
    console.error(error);
    if (error?.status === 401 || !APP.token) {
      renderAuth(initialAuthTab(), 'Сессия завершилась. Войдите снова.');
      return;
    }
    appRoot.innerHTML = `<main class="startup-screen"><div class="startup-card"><div class="empty-icon">⚠️</div><h1>Не удалось открыть приложение</h1><p>${escapeHtml(error.message || 'Проверьте соединение и повторите попытку.')}</p><div class="dialog-form-actions"><button class="btn btn-primary" type="button" data-startup-retry>Повторить</button><button class="btn btn-ghost" type="button" data-startup-login>Вернуться ко входу</button></div></div></main>`;
    appRoot.querySelector('[data-startup-retry]')?.addEventListener('click', initializeApp);
    appRoot.querySelector('[data-startup-login]')?.addEventListener('click', () => { clearSession(false); renderAuth(initialAuthTab()); });
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initializeApp, { once: true });
} else {
  void initializeApp();
}
