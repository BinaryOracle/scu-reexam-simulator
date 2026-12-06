/** Root-only audit history; payloads and credentials are never requested or rendered. */
import {api, state} from './api.js?v=20261122-session-guard-v1';
import {$, el, button, confirmAction, notify} from './ui.js?v=20261114-ui-v17';

const endpoint = '/admin/operation-logs';
let generation = 0, sequence = 0, catalog = null, page = 1, snapshot = null;
let activeDialog = null, controller = null;
let deleting = false;
let filters = defaults();
function defaults() {return {actor_id: '', module: '', category: 'important', outcome: '', start_date: '', end_date: ''};}
function permitted() {return state.adminMode && state.user?.is_admin && state.user?.is_superadmin;}
function valid(key, token) {return key === generation && token === state.token && permitted() && !$('operationLogs').hidden;}
function stamp(value) {
  return new Intl.DateTimeFormat('zh-CN', {timeZone: catalog?.timezone || 'Asia/Shanghai',
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false}).format(new Date(value * 1000));
}
export function clearOperationLogs() {
  generation++; sequence++;
  controller?.abort(); controller = null;
  activeDialog?.close(); activeDialog?.remove(); activeDialog = null;
  $('operationLogs')?.replaceChildren();
}
export async function refreshOperationLogs() {
  clearOperationLogs();
  if (!permitted()) return;
  const key = generation, token = state.token, root = $('operationLogs');
  root.append(el('p', '正在加载操作日志…', 'audit-state'));
  try {
    catalog = await api(`${endpoint}/filters`);
    if (!valid(key, token)) return;
    page = 1; snapshot = null;
    render(); await load();
  } catch (error) {
    if (!valid(key, token)) return;
    root.replaceChildren(el('h1', '操作日志'), message('无法加载筛选信息', error.message, refreshOperationLogs));
  }
}
function message(title, text, retry) {
  const node = el('div', '', 'audit-state'); node.setAttribute('role', 'status');
  node.append(el('h3', title), el('p', text || '请稍后重试。', 'muted'));
  if (retry) node.append(button('重试', retry, 'button secondary'));
  return node;
}
function render() {
  const root = $('operationLogs'); root.replaceChildren();
  const heading = el('div', '', 'page-heading audit-heading'), title = el('div');
  title.append(el('span', 'ADMINISTRATOR ACTIVITY', 'eyebrow'), el('h1', '操作日志'),
    el('p', '查看管理员的操作与执行结果，追溯每一次后台变更。', 'muted'));
  const tools = el('div', '', 'audit-heading-actions');
  tools.append(button('按时间范围删除', openTimeDeletion, 'button secondary'),
    button('刷新记录', async () => {page = 1; snapshot = null; await load();}, 'button secondary'));
  heading.append(title, tools);
  root.append(heading);
  const card = el('div', '', 'audit-card'), form = el('form', '', 'audit-filters');
  const controls = {};
  function select(name, label, choices) {
    const wrap = el('label', '', 'audit-field'), control = el('select');
    control.setAttribute('aria-label', label);
    for (const [value, text] of choices) {const option = el('option', text); option.value = String(value); control.append(option);}
    control.value = filters[name]; controls[name] = control;
    wrap.append(el('span', label), control); form.append(wrap);
  }
  select('actor_id', '管理员', [['', '全部管理员'], ...catalog.actors.map(row => [row.id, row.label])]);
  select('module', '操作模块', [['', '全部模块'], ...catalog.modules.map(row => [row.id, row.label])]);
  select('category', '操作类别', [['important', '变更与敏感操作'], ['all', '全部操作'], ...catalog.categories.map(row => [row.id, row.label])]);
  select('outcome', '执行结果', [['', '全部结果'], ...catalog.outcomes.map(row => [row.id, row.label])]);
  for (const [name, label] of [['start_date', '开始日期'], ['end_date', '结束日期']]) {
    const wrap = el('label', '', 'audit-field'), control = el('input');
    control.type = 'date'; control.value = filters[name]; control.setAttribute('aria-label', label);
    controls[name] = control; wrap.append(el('span', label), control); form.append(wrap);
  }
  const actions = el('div', '', 'audit-filter-actions'), submit = el('button', '查询', 'button primary'); submit.type = 'submit';
  actions.append(submit, button('重置', async () => {filters = defaults(); page = 1; snapshot = null; render(); await load();}, 'button quiet'));
  form.append(actions);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    filters = Object.fromEntries(Object.entries(controls).map(([name, control]) => [name, control.value]));
    if (filters.start_date && filters.end_date && filters.start_date > filters.end_date) {
      sequence++; controller?.abort();
      const results = $('auditResults'); results.setAttribute('aria-busy', 'false');
      results.replaceChildren(message('日期范围有误', '开始日期不能晚于结束日期。')); return;
    }
    page = 1; snapshot = null; await load();
  });
  card.append(form);
  const note = el('p', '仅超级管理员可见 · 日期按平台时区统计 · 日志从功能上线后开始记录', 'audit-note');
  const results = el('div'); results.id = 'auditResults'; results.setAttribute('aria-live', 'polite');
  card.append(note, results); root.append(card);
}
async function load() {
  const key = generation, token = state.token, request = ++sequence;
  if (!valid(key, token)) return;
  controller?.abort(); controller = new AbortController();
  const params = new URLSearchParams({page: String(page), page_size: '20'});
  for (const [name, value] of Object.entries(filters)) if (value) params.set(name, value);
  if (snapshot !== null) params.set('snapshot_id', String(snapshot));
  const results = $('auditResults'); results.replaceChildren(el('p', '正在查询记录…', 'audit-state'));
  results.setAttribute('aria-busy', 'true');
  try {
    const result = await api(`${endpoint}?${params}`, {signal: controller.signal});
    if (!valid(key, token) || request !== sequence) return;
    snapshot = result.snapshot_id;
    const lastPage = Math.max(1, Math.ceil(result.total / result.page_size));
    if (page > lastPage) {page = lastPage; return await load();}
    renderResults(results, result);
  } catch (error) {
    if (!valid(key, token) || request !== sequence || error.name === 'AbortError') return;
    results.replaceChildren(message('操作日志暂时无法加载', error.message, load));
  } finally {
    if (valid(key, token) && request === sequence) results.setAttribute('aria-busy', 'false');
  }
}
function status(row) {return el('span', row.outcome_label, `audit-status audit-status-${row.outcome}`);}
function objectLabel(reference) {
  if (!reference) return '—';
  const labels = {uid: '用户', cid: '课程 / 比赛', course_id: '课程', lid: '直播课次', lesson_id: '课时',
    section_id: '章节', asset_id: '资料', qid: '题目', pid: '题目 / 套餐', iid: '面试', sid: '提交',
    aid: '公告', rid: '录播', mid: '资料', entry_id: '日志', purchase_id: '购买记录', item_id: '课时内容'};
  return reference.split(' · ').map(part => {
    const [name, value] = part.split('=');
    if (name === 'deleted_count') return `删除 ${value} 条`;
    if (name === 'start_date') return `从 ${value}`;
    if (name === 'end_date') return `至 ${value}`;
    return `${labels[name] || name} #${value}`;
  }).join(' · ');
}
function renderResults(root, result) {
  root.replaceChildren();
  const summary = el('div', '', 'audit-result-summary');
  summary.append(el('span', `共 ${result.total} 条记录`), el('span', '按操作时间从新到旧排列', 'muted')); root.append(summary);
  if (!result.items.length) {
    root.append(message('暂无符合条件的操作', '可调整筛选条件，或在管理员完成操作后刷新。')); return;
  }
  const selected = new Set(), checkboxes = [];
  const toolbar = el('div', '', 'audit-selection-bar'), selectionLabel = el('span', '已选 0 条');
  const batch = button('删除所选', () => removeLogs({mode: 'selected', entry_ids: [...selected], snapshot_id: result.snapshot_id}, batch), 'button secondary audit-danger');
  batch.disabled = true;
  toolbar.append(selectionLabel, batch, el('small', '仅选择当前页 · 删除后无法恢复', 'muted')); root.append(toolbar);
  const all = el('input'); all.type = 'checkbox'; all.setAttribute('aria-label', '选择当前页全部日志');
  function updateSelection() {
    selectionLabel.textContent = `已选 ${selected.size} 条`;
    batch.disabled = selected.size === 0;
    all.checked = selected.size === result.items.length;
    all.indeterminate = selected.size > 0 && !all.checked;
  }
  all.addEventListener('change', () => {
    selected.clear();
    for (const [id, checkbox] of checkboxes) {checkbox.checked = all.checked; if (all.checked) selected.add(id);}
    updateSelection();
  });
  const scroll = el('div', '', 'audit-table-scroll'); scroll.tabIndex = 0;
  scroll.setAttribute('aria-label', '管理员操作记录，可横向滚动');
  const table = el('table', '', 'audit-table'), head = el('thead'), headers = el('tr');
  const selectHead = el('th', '', 'audit-check'); selectHead.scope = 'col'; selectHead.append(all); headers.append(selectHead);
  for (const label of ['操作时间', '管理员', '模块与操作', '操作对象', '执行结果', '']) {
    const th = el('th', label); th.scope = 'col'; if (!label) th.setAttribute('aria-label', '记录详情'); headers.append(th);
  }
  head.append(headers); table.append(head);
  const body = el('tbody');
  for (const row of result.items) {
    const tr = el('tr'), selectionCell = el('td', '', 'audit-check'), checkbox = el('input');
    checkbox.type = 'checkbox'; checkbox.setAttribute('aria-label', `选择日志 #${row.id}`);
    checkbox.addEventListener('change', () => {if (checkbox.checked) selected.add(row.id); else selected.delete(row.id); updateSelection();});
    checkboxes.push([row.id, checkbox]); selectionCell.append(checkbox);
    const when = el('td', stamp(row.created), 'audit-time'), actor = el('td');
    actor.append(el('strong', row.actor_username), el('small', row.actor_role === 'superadmin' ? '超级管理员' : '管理员'));
    const action = el('td'); action.append(el('strong', row.action), el('small', row.module_label));
    const outcome = el('td'); outcome.append(status(row));
    const details = el('td'), actions = el('div', '', 'audit-row-actions');
    const remove = button('删除', () => removeLogs({mode: 'selected', entry_ids: [row.id], snapshot_id: result.snapshot_id}, remove), 'button quiet audit-detail-button audit-danger');
    actions.append(button('详情', () => openDetail(row.id), 'button quiet audit-detail-button'), remove); details.append(actions);
    tr.append(selectionCell, when, actor, action, el('td', objectLabel(row.object_ref), 'audit-object'), outcome, details); body.append(tr);
  }
  table.append(body); scroll.append(table); root.append(scroll);
  const pages = Math.max(1, Math.ceil(result.total / result.page_size)), footer = el('div', '', 'audit-pagination');
  const previous = button('上一页', async () => {page--; await load();}, 'button secondary'); previous.disabled = page <= 1;
  const next = button('下一页', async () => {page++; await load();}, 'button secondary'); next.disabled = page >= pages;
  footer.append(el('span', `第 ${page} / ${pages} 页`, 'muted'), previous, next); root.append(footer);
}
async function removeLogs(selection, trigger, dialog = null) {
  if (deleting || !permitted()) return;
  deleting = true; trigger.disabled = true;
  const key = generation, token = state.token, request = sequence;
  const stillValid = () => valid(key, token) && request === sequence && (!dialog || activeDialog === dialog);
  const report = message => {
    if (dialog && activeDialog === dialog) dialog.querySelector('.audit-delete-error').textContent = message;
    else notify(message, 'error');
  };
  try {
    const preview = await api(`${endpoint}/deletion-preview`, {method: 'POST', body: JSON.stringify(selection)});
    if (!stillValid()) return;
    if (!preview.count) {report('没有可删除的记录，请调整选择或日期范围。'); return;}
    const range = selection.mode === 'time' ? `${selection.start_date} 至 ${selection.end_date}（${preview.timezone || catalog.timezone}，包含首尾日期）范围内的全部管理员日志` : '选中的日志';
    const confirmed = await confirmAction(`将永久删除${range}，共 ${preview.count} 条。删除后无法恢复，删除动作本身将保留记录。`,
      {title: '删除操作日志', confirmText: `确认删除 ${preview.count} 条`, danger: true});
    if (!confirmed || !stillValid()) return;
    const result = await api(`${endpoint}/delete`, {method: 'POST', body: JSON.stringify({
      ...selection, snapshot_id: preview.snapshot_id, expected_count: preview.count,
    })});
    if (!valid(key, token)) return;
    if (dialog && activeDialog === dialog) dialog.close();
    notify(`已删除 ${result.deleted_count} 条操作日志。`);
    await load();
  } catch (error) {
    if (valid(key, token)) report(error.message || '删除未完成，请刷新记录后重试。');
  } finally {deleting = false; trigger.disabled = false;}
}
function openTimeDeletion() {
  activeDialog?.close();
  const previousFocus = document.activeElement, dialog = el('dialog', '', 'account-dialog audit-delete-dialog');
  dialog.setAttribute('aria-label', '按时间范围删除日志'); activeDialog = dialog;
  const header = el('div', '', 'dialog-header'), close = button('×', () => dialog.close(), 'icon-button');
  close.setAttribute('aria-label', '关闭时间删除'); header.append(el('h2', '按时间范围删除'), close);
  const body = el('div', '', 'dialog-body'), fields = el('div', '', 'audit-delete-dates'), dates = [];
  body.append(el('p', `删除所选日期内的全部管理员日志，不受列表筛选条件限制。日期按 ${catalog.timezone} 计算，包含首尾两天。`, 'audit-delete-help'));
  for (const label of ['删除开始日期', '删除结束日期']) {
    const field = el('label', '', 'audit-field'), input = el('input'); input.type = 'date'; input.required = true;
    input.setAttribute('aria-label', label); dates.push(input); field.append(el('span', label), input); fields.append(field);
  }
  const error = el('p', '', 'audit-delete-error'); error.setAttribute('role', 'alert');
  const actions = el('div', '', 'audit-delete-actions');
  const submit = button('查询并确认删除', async () => {
    const [start, end] = dates.map(input => input.value);
    if (!start || !end || start > end) {error.textContent = '请选择完整日期范围，开始日期不能晚于结束日期。'; return;}
    error.textContent = '';
    await removeLogs({mode: 'time', start_date: start, end_date: end}, submit, dialog);
  }, 'button secondary audit-danger');
  actions.append(button('取消', () => dialog.close(), 'button secondary'), submit);
  body.append(fields, error, actions); dialog.append(header, body); document.body.append(dialog); dialog.showModal();
  dialog.addEventListener('close', () => {dialog.remove(); if (activeDialog === dialog) activeDialog = null; previousFocus?.focus();}, {once: true});
}
async function openDetail(id) {
  const key = generation, token = state.token;
  activeDialog?.close();
  const previousFocus = document.activeElement, dialog = el('dialog', '', 'account-dialog audit-detail-dialog');
  activeDialog = dialog; dialog.setAttribute('aria-label', '操作记录详情');
  const header = el('div', '', 'dialog-header'), close = button('×', () => dialog.close(), 'icon-button'); close.setAttribute('aria-label', '关闭详情');
  header.append(el('h2', '操作记录详情'), close);
  const body = el('div', '', 'dialog-body'); body.append(el('p', '正在加载详情…', 'audit-state')); dialog.append(header, body);
  document.body.append(dialog); dialog.showModal();
  dialog.addEventListener('close', () => {dialog.remove(); if (activeDialog === dialog) activeDialog = null; previousFocus?.focus();}, {once: true});
  async function fetchDetail() {
    try {
      const row = await api(`${endpoint}/${id}`);
      if (!valid(key, token) || activeDialog !== dialog) return;
      body.replaceChildren();
      const title = el('div', '', 'audit-detail-title'); title.append(el('h3', row.action), status(row)); body.append(title);
      if (row.outcome === 'pending') body.append(el('p', '系统未能确认最终结果，请核查相关业务记录后再决定是否重试。', 'audit-pending-help'));
      const list = el('dl', '', 'audit-detail-grid');
      for (const [label, value] of [['操作时间', stamp(row.created)], ['管理员', `${row.actor_username} · #${row.actor_id}`],
        ['管理员身份', row.actor_role === 'superadmin' ? '超级管理员' : '管理员'], ['操作模块', row.module_label],
        ['操作对象', row.object_ref || '—'], ['请求编号', row.request_id], ['接口', `${row.method} ${row.route}`],
        ['HTTP 状态', row.status_code ?? '未确认'], ['处理耗时', `${row.duration_ms} ms`], ['连接来源', row.source_ip || '—']]) {
        list.append(el('dt', label), el('dd', String(value)));
      }
      body.append(list, el('p', '此处仅展示操作元数据，不保存密码、密钥、卡密原文或业务正文。', 'audit-note'));
    } catch (error) {
      if (valid(key, token) && activeDialog === dialog) body.replaceChildren(message('无法加载记录详情', error.message, fetchDetail));
    }
  }
  await fetchDetail();
}
