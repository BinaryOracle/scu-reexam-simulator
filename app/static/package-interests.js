/** User package discovery and private administrator purchase-enquiry follow-up. */
import { api, state } from './api.js?v=20261122-session-guard-v1';
import { $, el, button, emptyState, run, notify, dateTime, renderPagination, confirmAction } from './ui.js?v=20261114-ui-v17';
import { packageMoney } from './service-package-model.mjs?v=20261204-rebate-states-v1';
import { dialogShell, hydratePackageImages, refreshServicePackages } from './service-packages.js?v=20261207-package-removal-idempotency-v2';

let storeRequest = 0, adminRequest = 0, interestPage = 1, rebateRequestPage = 1, adminTab = 'catalog';
let adminSearch = '', adminStatus = '', rebateRequestSearch = '', rebateRequestStatus = '', searchTimer;
const labels = { pending: '等待发送', processing: '发送中', sent: '已发送', failed: '发送失败' };
function contactValue(label, value) {
  const line = el('div', '', 'interest-admin-contact-line');
  line.append(el('small', label), el('strong', value || '未填写'));
  return line;
}

function openInterest(item) {
  const token = state.token;
  const { dialog, body } = dialogShell(item.interest ? '更新购买联系方式' : '留下购买联系方式');
  const summary = el('div', '', 'interest-package-summary');
  summary.append(el('strong', item.name), el('span', packageMoney(item.price_fen)));
  body.append(summary);
  if (item.interest) {
    body.append(el('p', `你已于 ${dateTime(item.interest.created)} 提交购买意向。可在这里更新微信联系方式和飞书手机号。`, 'package-help'));
  } else {
    body.append(el('p', '提交意向无需付款。请填写微信联系方式和飞书手机号，便于我们联系并发送飞书邀请。', 'package-help'));
  }
  const form = el('form', '', 'interest-contact-form');
  const hasInterest = Boolean(item.interest);
  const legacyContact = item.interest?.contact || '';
  const legacyProfileContact = !item.wechat_id && !item.wechat_mobile ? (item.wechat_contact || '') : '';
  const inferredPhone = hasInterest
    ? item.interest.contact_type === 'phone' || (!item.interest.contact_type && /^(?:1\d{10}|\+[1-9]\d{6,14})$/.test(legacyContact))
    : /^(?:1\d{10}|\+[1-9]\d{6,14})$/.test(legacyProfileContact);
  const wechatId = el('input'); wechatId.maxLength = 80; wechatId.autocomplete = 'off';
  wechatId.spellcheck = false;
  wechatId.value = hasInterest ? (item.interest.wechat_id || '') : (item.wechat_id || (!inferredPhone ? legacyProfileContact : ''));
  wechatId.placeholder = '请输入微信号';
  const wechatIdLabel = el('label', '', 'interest-contact-field');
  wechatIdLabel.append(el('span', '微信号'), wechatId);
  const wechatMobile = el('input'); wechatMobile.maxLength = 16; wechatMobile.type = 'tel';
  wechatMobile.inputMode = 'tel'; wechatMobile.autocomplete = 'tel';
  wechatMobile.pattern = '(?:1[0-9]{10}|\\+[1-9][0-9]{6,14})';
  wechatMobile.placeholder = '11 位手机号，海外号码请带 + 国际区号';
  wechatMobile.value = hasInterest ? (item.interest.wechat_mobile || '') : (item.wechat_mobile || (inferredPhone ? legacyProfileContact : ''));
  const wechatMobileLabel = el('label', '', 'interest-contact-field');
  wechatMobileLabel.append(el('span', '微信手机号'), wechatMobile);
  const feishuLabel = el('label', '', 'interest-contact-field');
  const feishuCaption = el('span', '飞书手机号');
  const feishuMobile = el('input'); feishuMobile.required = true; feishuMobile.maxLength = 16;
  feishuMobile.type = 'tel'; feishuMobile.inputMode = 'tel'; feishuMobile.autocomplete = 'tel';
  feishuMobile.pattern = '(?:1[0-9]{10}|\+[1-9][0-9]{6,14})';
  feishuMobile.placeholder = '11 位手机号，海外号码请带 + 国际区号';
  feishuMobile.value = item.feishu_mobile || '';
  feishuLabel.append(feishuCaption, feishuMobile);
  const feedback = el('p', '', 'form-error interest-form-feedback'); feedback.hidden = true;
  feedback.setAttribute('role', 'alert');
  const privacy = el('p', '微信号、微信手机号用于套餐服务沟通；飞书手机号用于组织邀请。这些联系方式不会公开展示。', 'package-help interest-privacy');
  const actions = el('div', '', 'interest-form-actions');
  const cancel = button('取消', () => dialog.close());
  const submit = el('button', '确认提交', 'button primary'); submit.type = 'submit';
  actions.append(cancel, submit);
  form.append(el('p', '微信号和微信手机号任选一项填写即可；飞书手机号为必填。', 'package-help interest-contact-hint'),
    wechatIdLabel, wechatMobileLabel, feishuLabel, privacy, feedback, actions); body.append(form);
  for (const input of [wechatId, wechatMobile, feishuMobile]) input.addEventListener('input', () => {
    input.setCustomValidity(''); feedback.hidden = true;
  });
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (submit.disabled) return;
    const idValue = wechatId.value.trim(), phoneValue = wechatMobile.value.trim();
    const feishuValue = feishuMobile.value.trim();
    if (!idValue && !phoneValue) {
      wechatId.setCustomValidity('请至少填写微信号或微信手机号');
      wechatId.reportValidity(); return;
    }
    if (/\s/.test(idValue)) {
      wechatId.setCustomValidity('微信号不能包含空白字符');
      wechatId.reportValidity(); return;
    }
    if (phoneValue && !/^(?:1\d{10}|\+[1-9]\d{6,14})$/.test(phoneValue)) {
      wechatMobile.setCustomValidity('请输入有效的微信手机号');
      wechatMobile.reportValidity(); return;
    }
    if (!/^(?:1\d{10}|\+[1-9]\d{6,14})$/.test(feishuValue)) {
      feishuMobile.setCustomValidity('请输入有效的飞书手机号'); feishuMobile.reportValidity(); return;
    }
    const isUpdate = Boolean(item.interest);
    if (isUpdate && idValue === (item.interest.wechat_id || '') && phoneValue === (item.interest.wechat_mobile || '') && feishuValue === (item.feishu_mobile || '')) {
      notify('联系方式没有变化，无需重复更新。', 'info');
      dialog.close();
      return;
    }
    void run(async () => {
      submit.textContent = '正在提交…'; feedback.hidden = true;
      try {
        const kind = idValue ? 'wechat' : 'phone', primaryContact = idValue || phoneValue;
        await api('/package-interests', { method: 'POST', body: JSON.stringify({
          package_id: item.id, contact_type: kind, contact: primaryContact,
          wechat_id: idValue, wechat_mobile: phoneValue, feishu_mobile: feishuValue,
        }) });
        if (token !== state.token) return;
        if (dialog.open) dialog.close();
        notify(isUpdate ? '购买意向中的联系方式已更新，相关通知已发送。' : '购买意向已提交，微信联系方式和飞书手机号已保存到账号资料。');
        await refreshPackageStore();
      } catch (error) {
        if (token !== state.token || !dialog.open) return;
        feedback.textContent = error.message; feedback.hidden = false;
      } finally { submit.textContent = '确认提交'; }
    }, submit);
  });
  wechatId.focus();
}
function openDescription(item) {
  const { dialog, body } = dialogShell(item.name, true);
  body.append(el('strong', packageMoney(item.price_fen), 'store-detail-price'));
  const content = el('div', '', 'package-markdown store-detail-content');
  content.innerHTML = item.description_html || '<p>套餐说明整理中，可提交意向咨询详情。</p>';
  const actions = el('div', '', 'interest-form-actions');
  actions.append(button(item.interest ? '查看我的购买意向' : '有意向购买', () => {
    dialog.close(); openInterest(item);
  }, 'button primary'));
  body.append(content, actions); void hydratePackageImages(content, dialog);
}

export async function refreshPackageStore() {
  const root = $('packageStoreContent'), token = state.token, revision = ++storeRequest;
  root.replaceChildren(el('p', '正在加载套餐…', 'muted'));
  try {
    const items = await api('/service-packages');
    if (token !== state.token || revision !== storeRequest) return;
    root.replaceChildren();
    if (!items.length) {
      root.append(emptyState('套餐正在准备中', '暂无上架套餐，欢迎稍后再来看看。', '◇')); return;
    }
    const grid = el('div', '', 'package-store-grid');
    for (const item of items) {
      const card = el('article', '', 'panel store-package-card');
      card.append(el('span', `返利 ${item.rebate_basis_points / 100}%`, 'store-package-rebate'));
      card.append(el('span', '备考服务', 'store-package-label'), el('h2', item.name),
        el('strong', packageMoney(item.price_fen), 'store-package-price'));
      const template = document.createElement('template'); template.innerHTML = item.description_html;
      const summary = [...template.content.childNodes].map(node => node.textContent.trim()).join(' ').replace(/\s+/g, ' ').trim();
      card.append(el('p', summary || '了解套餐服务内容，选择适合你的备考方案。', 'store-package-description'));
      const actions = el('div', '', 'store-package-actions');
      actions.append(button('查看详情', () => openDescription(item), 'button quiet'),
        button(item.interest ? '更新联系方式' : '有意向购买', () => openInterest(item), `button ${item.interest ? 'secondary' : 'primary'}`));
      card.append(actions);
      if (item.interest) card.append(el('small', '已提交意向，可更新联系方式。', 'store-interest-saved'));
      grid.append(card);
    }
    root.append(grid);
  } catch (error) {
    if (token !== state.token || revision !== storeRequest) return;
    const box = emptyState('套餐暂时无法加载', error.message, '◇');
    box.append(button('重新加载', refreshPackageStore)); root.replaceChildren(box);
  }
}

export async function refreshPackageManagement() {
  if (!$('packageCatalogTab').dataset.ready) {
    $('packageCatalogTab').dataset.ready = 'true';
    for (const [id, value] of [['packageCatalogTab', 'catalog'], ['packageInterestsTab', 'interests'], ['packageRebateRequestsTab', 'rebates']]) {
      $(id).addEventListener('click', () => { selectTab(value); if (value === 'interests') void refreshPurchaseInterests(); if (value === 'rebates') void refreshRebateRequests(); });
    }
    $('packageInterestSearch').addEventListener('input', event => {
      adminSearch = event.target.value.trim(); interestPage = 1; clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { if (!$('servicePackages').hidden) void refreshPurchaseInterests(); }, 300);
    });
    $('packageInterestStatus').addEventListener('change', event => {
      adminStatus = event.target.value; interestPage = 1; void refreshPurchaseInterests();
    });
    $('refreshPackageInterests').addEventListener('click', () => void refreshPurchaseInterests());
    $('packageRebateRequestSearch').addEventListener('input', event => {
      rebateRequestSearch = event.target.value.trim(); rebateRequestPage = 1; clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { if (!$('servicePackages').hidden && adminTab === 'rebates') void refreshRebateRequests(); }, 300);
    });
    $('packageRebateRequestStatus').addEventListener('change', event => {
      rebateRequestStatus = event.target.value; rebateRequestPage = 1; void refreshRebateRequests();
    });
    $('refreshPackageRebateRequests').addEventListener('click', () => void refreshRebateRequests());
  }
  selectTab(adminTab);
  await refreshServicePackages();
  if (adminTab === 'interests') await refreshPurchaseInterests();
  if (adminTab === 'rebates') await refreshRebateRequests();
}

function selectTab(value) {
  adminTab = value;
  $('servicePackageCatalogPanel').hidden = value !== 'catalog';
  $('packageInterestsPanel').hidden = value !== 'interests';
  $('packageRebateRequestsPanel').hidden = value !== 'rebates';
  $('newServicePackage').hidden = value !== 'catalog';
  for (const [id, tab] of [['packageCatalogTab', 'catalog'], ['packageInterestsTab', 'interests'], ['packageRebateRequestsTab', 'rebates']]) {
    $(id).classList.toggle('active', value === tab);
    $(id).setAttribute('aria-pressed', String(value === tab));
  }
}

export async function refreshRebateRequests() {
  const root = $('packageRebateRequestsContent'), token = state.token, revision = ++adminRequest;
  root.replaceChildren(el('p', '正在加载返利请求…', 'muted'));
  const query = new URLSearchParams({ page: rebateRequestPage, page_size: 10, q: rebateRequestSearch, mail_status: rebateRequestStatus });
  try {
    const data = await api(`/admin/rebate-requests?${query}`);
    if (token !== state.token || revision !== adminRequest) return;
    if (rebateRequestPage > 1 && !data.items.length) { rebateRequestPage = Math.max(1, Math.ceil(data.total / 10)); return refreshRebateRequests(); }
    root.replaceChildren();
    if (!data.email_configured) root.append(el('p', '邮件服务尚未就绪。返利请求会正常保存，请配置邮件服务后重试发送失败的通知。', 'interest-mail-warning'));
    if (!data.items.length) root.append(emptyState('暂无返利请求', rebateRequestSearch || rebateRequestStatus ? '调整搜索或邮件状态筛选。' : '用户提交返利兑换申请后，会显示在这里。', '◇'));
    else {
      const list = el('div', '', 'interest-admin-list rebate-request-list');
      for (const item of data.items) {
        const row = el('article', '', 'interest-admin-row rebate-request-row');
        const identity = el('div', '', 'interest-admin-identity');
        identity.append(el('small', '申请人'), el('strong', item.username), el('small', dateTime(item.created)));
        const referred = el('div', '', 'interest-admin-identity');
        referred.append(el('small', '邀请用户'), el('strong', item.referred_username));
        const wechatId = contactValue('微信号', item.wechat_id);
        const wechatMobile = contactValue('微信手机号', item.wechat_mobile);
        const summary = el('div', '', 'interest-admin-package rebate-request-details');
        summary.append(el('small', '返利总额'), el('strong', packageMoney(item.amount_fen)));
        for (const detail of item.details) {
          summary.append(el('span', `${detail.package_name} · ${packageMoney(detail.rebate_fen)}（${detail.rebate_basis_points / 100}%）`));
        }
        const mail = el('div', '', 'interest-admin-mail');
        mail.append(el('small', '邮件通知'), el('span', labels[item.mail_status], `interest-mail-state ${item.mail_status}`));
        if (item.mail_error) mail.append(el('small', item.mail_error, 'interest-mail-error'));
        const actions = el('div', '', 'interest-admin-actions');
        const remove = button('删除', async () => {
          if (!await confirmAction(`确认删除「${item.username}」提交的返利请求吗？申请快照、联系方式与通知记录将被清除，已发送邮件无法撤回；这不会更改邀请返利的兑换状态。`,
            { title: '删除返利请求？', confirmText: '确认删除', danger: true })) return;
          if (token !== state.token) return;
          await api(`/admin/rebate-requests/${item.id}`, { method: 'DELETE' });
          if (token !== state.token) return;
          notify('返利请求已删除。'); await refreshRebateRequests();
        }, 'button secondary package-delete-button');
        remove.setAttribute('aria-label', `删除 ${item.username} 的返利请求`);
        actions.append(remove);
        row.append(identity, referred, wechatId, wechatMobile, summary, mail, actions); list.append(row);
      }
      root.append(list);
    }
    const footer = el('div', '', 'interest-list-footer'); footer.append(el('span', `共 ${data.total} 条返利请求`));
    const pager = el('div', '', 'package-pagination');
    renderPagination(pager, rebateRequestPage, data.total, 10, async value => { rebateRequestPage = value; await refreshRebateRequests(); });
    footer.append(pager); root.append(footer);
  } catch (error) {
    if (token !== state.token || revision !== adminRequest) return;
    const box = emptyState('返利请求暂时无法加载', error.message, '◇');
    box.append(button('重新加载', refreshRebateRequests)); root.replaceChildren(box);
  }
}

export async function refreshPurchaseInterests() {
  const root = $('packageInterestsContent'), token = state.token, revision = ++adminRequest;
  root.replaceChildren(el('p', '正在加载购买意向…', 'muted'));
  const query = new URLSearchParams({ page: interestPage, page_size: 10, q: adminSearch, mail_status: adminStatus });
  try {
    const data = await api(`/admin/package-interests?${query}`);
    if (token !== state.token || revision !== adminRequest) return;
    if (interestPage > 1 && !data.items.length) { interestPage = Math.max(1, Math.ceil(data.total / 10)); return refreshPurchaseInterests(); }
    root.replaceChildren();
    if (!data.email_configured) root.append(el('p', '邮件服务尚未就绪。购买意向会正常保存，请配置 email_auth 的 SMTP 账号后重试发送失败的通知。', 'interest-mail-warning'));
    if (!data.items.length) root.append(emptyState('暂无购买意向', adminSearch || adminStatus ? '调整搜索或邮件状态筛选。' : '用户提交套餐购买意向后，会显示在这里。', '◇'));
    else {
      const list = el('div', '', 'interest-admin-list purchase-interest-list');
      for (const item of data.items) {
        const row = el('article', '', 'interest-admin-row');
        const user = el('div', '', 'interest-admin-identity');
        user.append(el('strong', item.username), el('small', dateTime(item.created)));
        const pack = el('div', '', 'interest-admin-package');
        pack.append(el('small', '意向套餐'), el('strong', item.package_name), el('span', packageMoney(item.price_fen)));
        const wechatId = contactValue('微信号', item.wechat_id);
        const wechatMobile = contactValue('微信手机号', item.wechat_mobile);
        const feishuMobile = contactValue('飞书手机号', item.feishu_mobile);
        const mail = el('div', '', 'interest-admin-mail');
        mail.append(el('small', '邮件通知'), el('span', labels[item.mail_status], `interest-mail-state ${item.mail_status}`));
        if (item.mail_error) mail.append(el('small', item.mail_error, 'interest-mail-error'));
        if (item.mail_status === 'failed') mail.append(button('重试发送', async () => {
          await api(`/admin/package-interests/${item.id}/retry-email`, { method: 'POST' });
          if (state.token !== token) return;
          notify('已安排重试，请刷新查看发送结果。', 'info'); await refreshPurchaseInterests();
        }, 'text-button'));
        const actions = el('div', '', 'interest-admin-actions');
        const remove = button('删除', async () => {
          if (!await confirmAction(`确认删除「${item.username}」对「${item.package_name}」的购买意向吗？联系方式与通知记录会被清除，已发送邮件无法撤回。删除不会影响实际购买和已开通权益，用户之后可以重新提交意向。`,
            { title: '删除购买意向？', confirmText: '确认删除', danger: true })) return;
          if (token !== state.token) return;
          await api(`/admin/package-interests/${item.id}`, { method: 'DELETE' });
          if (token !== state.token) return;
          notify('购买意向已删除。'); await refreshPurchaseInterests();
        }, 'button secondary package-delete-button');
        remove.setAttribute('aria-label', `删除 ${item.username} 的 ${item.package_name} 购买意向`);
        actions.append(remove);
        row.append(user, pack, wechatId, wechatMobile, feishuMobile, mail, actions); list.append(row);
      }
      root.append(list);
    }
    const footer = el('div', '', 'interest-list-footer'); footer.append(el('span', `共 ${data.total} 条购买意向`));
    const pager = el('div', '', 'package-pagination');
    renderPagination(pager, interestPage, data.total, 10, async value => { interestPage = value; await refreshPurchaseInterests(); });
    footer.append(pager); root.append(footer);
  } catch (error) {
    if (token !== state.token || revision !== adminRequest) return;
    const box = emptyState('购买意向暂时无法加载', error.message, '◇');
    box.append(button('重新加载', refreshPurchaseInterests)); root.replaceChildren(box);
  }
}

function clearPrivateInterests() {
  ++storeRequest; ++adminRequest; clearTimeout(searchTimer);
  interestPage = 1; rebateRequestPage = 1; adminSearch = ''; adminStatus = ''; rebateRequestSearch = ''; rebateRequestStatus = ''; adminTab = 'catalog';
  if ($('packageInterestSearch')) $('packageInterestSearch').value = '';
  if ($('packageInterestStatus')) $('packageInterestStatus').value = '';
  if ($('packageRebateRequestSearch')) $('packageRebateRequestSearch').value = '';
  if ($('packageRebateRequestStatus')) $('packageRebateRequestStatus').value = '';
  for (const id of ['packageStoreContent', 'packageInterestsContent', 'packageRebateRequestsContent']) $(id)?.replaceChildren();
  for (const dialog of document.querySelectorAll('.package-dialog[open]')) dialog.close();
}
window.addEventListener('session-expired', clearPrivateInterests);
window.addEventListener('account-session-ended', clearPrivateInterests);
window.addEventListener('access-denied', clearPrivateInterests);
