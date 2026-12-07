import { renderHeaderPoints } from './header-points.js?v=20261206-v1';
/** Interview balances and voucher administration have no external shop API. */
import { api, state } from "./api.js?v=20261122-session-guard-v1";
import { $, el, button, emptyState, notify, run, dateTime, badge, confirmAction } from "./ui.js?v=20261114-ui-v17";
import { refreshAccountSettings, setupAccountSettings } from "./profile-account.js?v=20261122-profile-load-guard-v1";

import { refreshTransfers } from "./credit-transfers.js?v=20261205-floating-replay-v1";

import { purchaseSummaryButton, openPurchaseDetails, rebateText } from './service-packages.js?v=20261207-package-removal-idempotency-v2';
import { packageMoney } from './service-package-model.mjs?v=20261204-rebate-states-v1';
import { dialogShell } from './service-packages.js?v=20261207-package-removal-idempotency-v2';

let voucherPackage = "";
let voucherPage = 1;
let voucherRequest = 0;
let voucherSearchTimer;
let defaultPointsDirty = false;
let pointsSettingsDirty = false;
let packageOptions = [];
let profilePoints = 0;
let unitPointsCost = 1;
let purchaseRequestKey = null;
let purchaseQuantity = null;
let purchaseToken = null;
let purchaseBusy = false;
let profileRequest = 0;
let referralRequest = 0;
let interviewShopRequest = 0;
const money = value => `¥${(value / 100).toFixed(2)}`;
const download = (text, name) => {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  const link = el("a"); link.href = url; link.download = name; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

export async function readCreditSettings() {
  return api("/admin/credit-settings");
}

function voucherLoading() {
  for (const id of ["voucherTotal", "voucherUnused", "voucherRedeemed", "voucherPageLabel"]) $(id).textContent = "—";
  $("voucherPrevious").disabled = true; $("voucherNext").disabled = true;
  $("voucherList").setAttribute("aria-busy", "true");
  $("voucherList").replaceChildren(el("p", "正在加载卡密…", "muted"));
}

export async function refreshVouchers() {
  clearTimeout(voucherSearchTimer);
  const request = ++voucherRequest;
  voucherLoading();
  try {
  const settings = await readCreditSettings();
  if (request !== voucherRequest) return;
  if (!defaultPointsDirty) $("defaultPoints").value = settings.default_points;
  packageOptions = settings.packages;
  if (!packageOptions.some(item => item.id === voucherPackage)) voucherPackage = packageOptions[0]?.id || "";
  $("deleteVoucherPackage").disabled = !settings.packages.some(item => item.id === voucherPackage);
  $("exportVouchers").disabled = !voucherPackage;
  if (!pointsSettingsDirty) $("interviewPointsCost").value = settings.interview_points_cost;
  const rewardForm = $("pointsRewardRulesForm");
  for (const key of ['invite_signup_points', 'training_checkin_points_per_week', 'coding_checkin_points_per_week', 'training_questions_per_reward', 'training_contribution_points', 'coding_questions_per_reward', 'coding_contribution_points'])
    rewardForm.elements.namedItem(key).value = settings.reward_rules[key];
  settings.reward_rules.leaderboard_rewards.forEach((value, index) => { rewardForm.elements.namedItem(`leaderboard_${index + 1}`).value = value; });
  settings.reward_rules.contest_rewards.forEach((value, index) => { rewardForm.elements.namedItem(`contest_${index + 1}`).value = value; });
  const selected = $("voucherGeneratePackage").value;
  $("voucherGeneratePackage").replaceChildren(...settings.packages.map(item => {
    const option = el("option", `${money(item.price_fen)} / ${item.credits} 积分`); option.value = item.id; return option;
  }));
  $("voucherGeneratePackage").value = settings.packages.some(item => item.id === selected) ? selected : settings.packages[0]?.id || "";
  $("voucherGenerateForm").querySelector('[type="submit"]').disabled = !settings.packages.length;
  $("voucherPackageTabs").replaceChildren(...packageOptions.map(item => {
    const control = button(`${money(item.price_fen)} / ${item.credits} 积分`, () => {
      voucherPackage = item.id; voucherPage = 1; $("voucherBatch").value = "";
      return refreshVouchers();
    }, item.id === voucherPackage ? "selected" : "");
    control.dataset.voucherPackage = item.id;
    control.setAttribute("aria-pressed", String(item.id === voucherPackage));
    return control;
  }));
  const query = new URLSearchParams({ status: $("voucherStatus").value,
    q: $("voucherSearch").value.trim(), batch: $("voucherBatch").value.trim(), page: voucherPage });
  if (voucherPackage) query.set("package", voucherPackage);
  const data = await api(`/admin/vouchers?${query}`);
  if (request !== voucherRequest) return;
  $("voucherList").removeAttribute("aria-busy");
  $("voucherCount").max = settings.max_voucher_batch;
  $("voucherMaxHint").textContent = `每批最多 ${settings.max_voucher_batch} 张；每张卡密只能兑换一次。`;
  $("voucherTotal").textContent = data.total;
  $("voucherUnused").textContent = data.unused;
  $("voucherRedeemed").textContent = data.redeemed;
  $("voucherPageLabel").textContent = `${voucherPage} / ${Math.max(1, Math.ceil(data.total / data.page_size))}`;
  $("voucherPrevious").disabled = voucherPage <= 1;
  $("voucherNext").disabled = voucherPage * data.page_size >= data.total;
  if (!data.items.length) {
    $("voucherList").replaceChildren(emptyState("暂无匹配的卡密", "切换套餐或筛选条件，也可以生成一批新卡密。", "◇"));
    return;
  }
  const wrap = el("div", "", "table-scroll");
  const table = el("table", "", "voucher-table");
  const mobileList = el("div", "", "voucher-mobile-list");
  const head = el("thead"); const titles = el("tr");
  for (const title of ["卡密", "批次", "积分 / 标价", "兑换状态", "兑换用户", "兑换时间"]) {
    const cell = el("th", title); cell.scope = "col"; titles.append(cell);
  }
  head.append(titles);
  const body = el("tbody");
  for (const item of data.items) {
    const row = el("tr");
    const code = el("td");
    const makeCopyButton = () => {
      const copy = button(item.code, async () => {
        await navigator.clipboard.writeText(item.code);
        notify("卡密已复制。");
      }, "voucher-code");
      copy.title = "复制此卡密";
      return copy;
    };
    code.append(makeCopyButton());
    const batch = el("td");
    const makeBatchButton = () => {
      const batchButton = button(item.batch.slice(0, 8), () => {
        $("voucherBatch").value = item.batch; voucherPage = 1; return refreshVouchers();
      }, "text-button mono");
      batchButton.title = `筛选批次 ${item.batch} · 生成于 ${dateTime(item.created)}`;
      return batchButton;
    };
    batch.append(makeBatchButton());
    const redeemed = Boolean(item.redeemed_at);
    const status = el("td"); status.append(badge(redeemed ? "已兑换" : "未兑换", redeemed ? "green" : "orange"));
    row.append(code, batch, el("td", `${item.credits} 积分 / ${money(item.price_fen)}`), status,
      el("td", item.redeemed_by || "—"), el("td", item.redeemed_at ? dateTime(item.redeemed_at) : "—"));
    body.append(row);

    const card = el("article", "", "voucher-mobile-card");
    const cardHeading = el("div", "", "voucher-mobile-heading");
    const cardCode = el("div", "", "voucher-mobile-code");
    cardCode.append(el("span", "卡密"), makeCopyButton());
    cardHeading.append(cardCode, badge(redeemed ? "已兑换" : "未兑换", redeemed ? "green" : "orange"));
    const details = el("dl", "", "voucher-mobile-details");
    const addField = (label, value) => {
      const field = el("div", "", "voucher-mobile-field");
      field.append(el("dt", label), el("dd", value));
      details.append(field);
      return field.querySelector("dd");
    };
    addField("批次", "").append(makeBatchButton());
    addField("套餐", `${item.credits} 积分 / ${money(item.price_fen)}`);
    addField("兑换用户", item.redeemed_by || "—");
    addField("兑换时间", item.redeemed_at ? dateTime(item.redeemed_at) : "—");
    card.append(cardHeading, details);
    mobileList.append(card);
  }
  table.append(head, body); wrap.append(table);
  const results = el("div", "", "voucher-results");
  results.append(wrap, mobileList);
  $("voucherList").replaceChildren(results);
  } catch (error) {
    if (request !== voucherRequest) return;
    $("voucherList").removeAttribute("aria-busy");
    const message = emptyState("卡密加载失败", "请检查网络连接后重试。", "◇");
    message.append(button("重新加载", refreshVouchers));
    $("voucherList").replaceChildren(message);
    throw error;
  }
}

export async function refreshProfile() {
  const request = ++profileRequest, token = state.token;
  const contributionRoot = $("profileContribution");
  const transferRoot = $("profileTransfers");
  contributionRoot.hidden = true;
  transferRoot.hidden = true;
  const data = await api("/profile");
  if (request !== profileRequest || token !== state.token || !state.user) return;
  state.user.interview_credits = data.remaining;
  state.user.points = data.points;
  renderHeaderPoints();
  profilePoints = data.points;
  unitPointsCost = data.interview_points_cost;
  $("interviewPointsShop").hidden = Boolean(data.is_admin || state.adminMode);
  $("profilePoints").textContent = `${data.points.toLocaleString("zh-CN")} 积分`;
  $("profilePointsStat").hidden = data.is_admin;
  $("profilePointsHistorySection").hidden = data.is_admin;
  $("pointsProductPrice").textContent = `${unitPointsCost} 积分 / 次`;
  updatePurchaseTotal();
  renderPointsHistory(data.points_history);
  $("profileUsername").textContent = data.username;
  $("profileLoginEmail").hidden = !state.user.email;
  $("profileLoginEmail").textContent = state.user.email ? `登录邮箱：${state.user.email}` : "";
  $("profileAllowanceLabel").textContent = data.is_admin ? "模拟面试" : "剩余模拟面试次数";
  $("profileRemaining").textContent = data.is_admin ? "已开通" : `${data.remaining} 次`;
  $("profileAllowanceHint").textContent = data.is_admin ? "随时开始你的下一场练习" : "正式开始一场面试消耗 1 次";
  $("profileAmount").textContent = money(data.redeemed_amount_fen);
  $("profileRedeemCount").textContent = `${data.redemptions.length} 张`;
  const shop = $("voucherShopLink");
  const voucherSection = $("profileVoucherSection");
  const redemptionStats = $("profileRedemptionStats");
  const redemptionCount = $("profileRedemptionStatsCount");
  const redemptionHistory = $("profileRedemptionHistorySection");
  voucherSection.hidden = Boolean(data.is_admin);
  redemptionStats.hidden = Boolean(data.is_admin);
  redemptionCount.hidden = Boolean(data.is_admin);
  redemptionHistory.hidden = Boolean(data.is_admin);
  shop.hidden = !data.shop_url || Boolean(data.is_admin);
  if (data.shop_url) shop.href = data.shop_url;
  else shop.removeAttribute("href");
  if (!data.redemptions.length) {
    $("redemptionHistory").replaceChildren(emptyState("暂无兑换记录", "兑换成功后，获得的积分和对应套餐金额会显示在这里。", "◇"));
  } else {
    const list = el("div", "", "redemption-list");
    for (const record of data.redemptions) {
      const row = el("article", "", "redemption-record");
      const copy = el("div");
      copy.append(el("strong", `新增 ${record.points} 积分`), el("p", `卡密尾号 ${record.code_suffix} · ${dateTime(record.redeemed_at)}`));
      row.append(copy, el("span", money(record.amount_fen), "redemption-price"));
      list.append(row);
    }
    $("redemptionHistory").replaceChildren(list);
  }
  try { refreshAccountSettings(); }
  catch (error) {
    console.error("Account settings could not be refreshed", error);
    $("profileAccountUsername").textContent = data.username;
  }
  try { await refreshTransfers(data, refreshProfile); }
  catch {
    if (request !== profileRequest || token !== state.token) return;
    const message = emptyState("转赠记录暂时无法加载", "余额和兑换信息已更新；请稍后重试查看转赠记录。", "◇");
    message.append(button("重新加载", () => { void refreshProfile(); }, "button secondary"));
    transferRoot.replaceChildren(message);
    transferRoot.hidden = false;
  }
  try {
    const contribution = await api("/training/contribution-rewards");
    if (request !== profileRequest || token !== state.token) return;
    contributionRoot.replaceChildren();
    const contributionHeading = el("div", "", "contribution-heading");
    contributionHeading.append(el("div", "题库贡献奖励", "eyebrow"),
      el("h2", contribution.exempt ? "管理员账号不参与奖励" : "分享题目，获得积分"));
    const contributionProgress = el("p", contribution.exempt
      ? "普通用户投稿审核通过并公开后计入奖励。"
      : "当前规则：每 " + contribution.policy.questions_per_reward + " 道公开题奖励 " +
        contribution.policy.credits_per_reward + " 积分；本规则下已通过 " + contribution.approved_count +
        " 道，再通过 " + contribution.remaining_questions + " 道可达下一奖励。", "muted");
    contributionRoot.append(contributionHeading, contributionProgress);
    if (!contribution.exempt) {
      const history = el("div", "", "contribution-history");
      for (const grant of contribution.grants.slice(0, 5))
        history.append(el("span", "+" + grant.credits + " 积分 · " + new Date(grant.created * 1000).toLocaleDateString("zh-CN")));
      if (!contribution.grants.length) history.append(el("span", "审核通过的投稿达到规则数量后，会在这里显示奖励记录。"));
      contributionRoot.append(history);
    }
    contributionRoot.hidden = false;
  } catch {
    if (request !== profileRequest || token !== state.token) return;
    const message = emptyState("贡献奖励信息暂时无法加载", "账户余额与兑换记录仍可正常查看。", "◇");
    message.append(button("重新加载", () => { void refreshProfile(); }, "button secondary"));
    contributionRoot.replaceChildren(message);
    contributionRoot.hidden = false;
  }
}

export async function refreshInterviewShop() {
  const request = ++interviewShopRequest, token = state.token;
  const data = await api("/profile");
  if (request !== interviewShopRequest || token !== state.token || !state.user) return;
  state.user.interview_credits = data.remaining;
  state.user.points = data.points;
  renderHeaderPoints();
  profilePoints = data.points;
  unitPointsCost = data.interview_points_cost;
  $("interviewPointsShop").hidden = Boolean(data.is_admin || state.adminMode);
  $("pointsProductPrice").textContent = `${unitPointsCost} 积分 / 次`;
  updatePurchaseTotal();
  $("interviewQuotaText").textContent = data.is_admin
    ? "模拟面试已开通"
    : `剩余 ${data.remaining} 次模拟面试 · 正式开始时消耗 1 次`;
}

async function openRebateRequest(item) {
  const path = `/profile/referrals/${item.id}/rebate-request`;
  const preview = await api(path);
  const { dialog, body } = dialogShell(`返利兑换申请 · ${item.username}`);
  body.append(el('p', '申请兑换以下待兑换返利。提交后状态仍为待兑换，平台核对并实际发放后再标记为已兑换。', 'package-help'));
  const total = el('div', '', 'rebate-request-total');
  total.append(el('span', '本次申请金额'), el('strong', packageMoney(preview.amount_fen)));
  const breakdown = el('div', '', 'rebate-request-breakdown');
  breakdown.append(el('strong', '套餐返利明细'));
  for (const purchase of preview.items) {
    const row = el('div', '', 'rebate-request-item');
    const label = el('div');
    label.append(el('strong', purchase.package_name),
      el('small', `购买金额 ${packageMoney(purchase.price_fen)} · 返利比例 ${(purchase.rebate_basis_points / 100).toFixed(2)}%`));
    row.append(label, el('strong', packageMoney(purchase.rebate_fen)));
    breakdown.append(row);
  }
  body.append(total, breakdown);
  const previous = preview.request;
  if (previous) {
    const receipt = el('div', '', 'rebate-request-receipt');
    const status = previous.mail_status === 'failed' ? '申请已保存，通知发送失败，可更新联系方式或重试' : previous.mail_status === 'sent' ? '返利申请已提交' : '申请已保存，通知正在发送';
    receipt.append(el('strong', status), el('span', `微信号：${previous.wechat_id || '未填写'} · 微信手机号：${previous.wechat_mobile || '未填写'}`));
    if (previous.mail_error) receipt.append(el('small', previous.mail_error));
    body.append(receipt);
  }
  const form = el('form', '', 'interest-contact-form rebate-request-form');
  const makeContactField = (caption, type, maxLength, value, placeholder) => {
    const label = el('label', '', 'interest-contact-field');
    const input = el('input'); input.type = type; input.maxLength = maxLength; input.value = value || '';
    input.autocomplete = 'off'; input.spellcheck = false; input.placeholder = placeholder;
    if (type === 'tel') { input.inputMode = 'tel'; input.pattern = '(?:1[0-9]{10}|\\+[1-9][0-9]{6,14})'; }
    label.append(el('span', caption), input); return { label, input };
  };
  const wechatId = makeContactField('微信号', 'text', 80,
    previous ? previous.wechat_id : preview.wechat_id, '请输入微信号');
  const wechatMobile = makeContactField('微信手机号', 'tel', 16,
    previous ? previous.wechat_mobile : preview.wechat_mobile, '11 位手机号，海外号码请带 + 国际区号');
  const feedback = el('p', '', 'form-error interest-form-feedback'); feedback.hidden = true;
  feedback.setAttribute('role', 'alert');
  const actions = el('div', '', 'interest-form-actions');
  actions.append(button('取消', () => dialog.close()), (() => {
    const submit = el('button', previous ? (previous.mail_status === 'failed' ? '更新联系方式或重试通知' : '更新联系方式') : '提交兑换申请', 'button primary');
    submit.type = 'submit'; return submit;
  })());
  form.append(el('strong', previous ? '更新返利申请联系方式' : '填写返利申请联系方式', 'interest-contact-heading'),
    el('p', '微信号和微信手机号任选一项填写即可。', 'package-help interest-contact-hint'),
    wechatId.label, wechatMobile.label,
    el('p', '联系方式仅用于联系本次返利申请，不会对其他用户公开。', 'package-help interest-privacy'), feedback, actions);
  body.append(form);
  for (const input of [wechatId.input, wechatMobile.input]) input.addEventListener('input', () => { input.setCustomValidity(''); feedback.hidden = true; });
  form.addEventListener('submit', event => {
    event.preventDefault();
    const idValue = wechatId.input.value.trim(), mobileValue = wechatMobile.input.value.trim();
    if (!idValue && !mobileValue) {
      feedback.textContent = '请至少填写微信号或微信手机号。'; feedback.hidden = false; wechatId.input.focus(); return;
    }
    if (idValue && /\s/.test(idValue)) { feedback.textContent = '微信号不能包含空格。'; feedback.hidden = false; wechatId.input.focus(); return; }
    if (mobileValue && !/^(?:1\d{10}|\+[1-9]\d{6,14})$/.test(mobileValue)) { feedback.textContent = '请输入有效的微信手机号。'; feedback.hidden = false; wechatMobile.input.focus(); return; }
    const unchanged = previous && (previous.wechat_id || '') === idValue && (previous.wechat_mobile || '') === mobileValue;
    if (unchanged && previous.mail_status !== 'failed') {
      notify('联系方式没有变化，无需重复更新。', 'info');
      dialog.close();
      return;
    }
    const submit = form.querySelector('[type="submit"]');
    void run(async () => {
      try {
        const result = await api(path, { method: 'POST', body: JSON.stringify({ wechat_id: idValue, wechat_mobile: mobileValue }) });
        if (dialog.open) dialog.close();
        notify(result.mail_status === 'failed' ? '申请已保存，但邮件通知失败；请稍后重试。' : previous && !unchanged ? '返利申请中的联系方式已更新，相关通知已发送。' : '返利兑换申请已提交，平台会核对后联系你。',
          result.mail_status === 'failed' ? 'error' : 'success');
      } catch (error) {
        if (!dialog.open) return;
        feedback.textContent = error.message; feedback.hidden = false;
      }
    }, submit);
  });
  wechatId.input.focus();
}

async function renderReferrals(request, token) {
  const root = $("referralContent");
  const data = await api('/profile/referrals');
  if (request !== referralRequest || token !== state.token) return;
  const pending = data.items.filter(item => item.rebate_status === 'pending').length;
  const redeemed = data.items.filter(item => item.rebate_status === 'redeemed').length;
  const stats = $('referralStats');
  const stat = (label, value, hint, tone = '') => {
    const card = el('article', '', `panel referral-stat${tone ? ` ${tone}` : ''}`);
    card.append(el('span', label), el('strong', value), el('small', hint));
    return card;
  };
  stats.replaceChildren(
    stat('注册奖励', `${data.signup_reward_points} 积分`, '每位新用户首次注册成功'),
    stat('邀请人数', String(data.total_invited), '已通过邀请码建立关系'),
    stat('待兑换返利', String(pending), '有返利等待兑换的邀请用户', 'pending'),
    stat('已兑换返利', String(redeemed), '管理员已确认完成兑换', 'settled'),
  );
  const title = el('div', '', 'referral-content-heading');
  title.append(el('div', 'YOUR REFERRAL', 'eyebrow'), el('h2', '分享邀请，查看返利'));
  const intro = el('p', `新用户首次注册并填写邀请码后，你将获得 ${data.signup_reward_points} 积分。`);
  const details = el('div', '', 'referral-policy');
  details.append(el('strong', '服务返利说明'), el('p', `邀请成功注册可获得 ${data.signup_reward_points} 积分；被邀请用户购买套餐后，按购买时该套餐的返利比例计算现金返利；每个套餐的价格、比例与返利金额可点击购买明细查看。点击邀请记录中的绿色「待兑换」按钮，填写微信号或微信绑定手机号即可提交兑换申请。`));
  const codeField = el('div', '', 'referral-share-field');
  const code = el('code', data.invite_code);
  const copyCode = button('复制邀请码', async () => {
    await navigator.clipboard.writeText(data.invite_code);
    notify('邀请码已复制。');
  }, 'button secondary');
  codeField.append(el('span', '我的邀请码'), code, copyCode);
  const url = new URL(window.location.href);
  url.hash = '';
  url.search = '';
  url.searchParams.set('invite', data.invite_code);
  const linkField = el('div', '', 'referral-share-field');
  const linkValue = el('input'); linkValue.readOnly = true; linkValue.value = url.toString(); linkValue.setAttribute('aria-label', '邀请注册链接');
  const copyLink = button('复制邀请链接', async () => {
    await navigator.clipboard.writeText(url.toString());
    notify('邀请链接已复制。');
  }, 'button secondary');
  linkField.append(el('span', '邀请链接'), linkValue, copyLink);
  const list = el('div', '', 'referral-list');
  if (!data.items.length) list.append(emptyState('还没有邀请记录', '分享邀请码或邀请链接，新用户首次注册时填写即可建立邀请关系。', '◇'));
  else {
    const head = el('div', '', 'referral-row referral-list-head');
    head.append(el('span', '用户名'), el('span', '套餐服务'), el('span', '返利'));
    list.append(head);
  }
  for (const item of data.items) {
    const row = el('article', '', 'referral-row');
    const identity = el('div', '', 'referral-identity');
    identity.append(el('strong', item.username), el('small', item.email || '未绑定邮箱'));
    const summary = purchaseSummaryButton(item, () => openPurchaseDetails(item));
    summary.classList.add('referral-service');
    const status = item.rebate_status === 'redeemed' ? 'redeemed' : item.rebate_status === 'pending' ? 'pending' : 'unset';
    const control = button(rebateText(status), () => openRebateRequest(item), `referral-rebate-state ${status}`);
    control.disabled = status !== 'pending';
    control.setAttribute('aria-label', `${item.username}的返利状态：${rebateText(status)}`);
    if (status === 'pending') control.title = '点击申请兑换这位用户产生的待返利金额';
    row.append(identity, summary, control);
    list.append(row);
  }
  const sharing = el('div', '', 'referral-share-grid');
  sharing.append(codeField, linkField);
  const recordsHeading = el('div', '', 'referral-records-heading');
  recordsHeading.append(el('h3', '邀请记录'), el('span', `${data.total_invited} 位用户`));
  root.replaceChildren(title, intro, sharing, details, recordsHeading, list);
}

export async function refreshReferrals() {
  const request = ++referralRequest, token = state.token;
  $('referralContent').replaceChildren(el('p', '正在加载邀请记录…', 'muted'));
  try { await renderReferrals(request, token); }
  catch (error) {
    if (request !== referralRequest || token !== state.token) return;
    const message = emptyState('邀请记录暂时无法加载', error.message, '◇');
    message.append(button('重新加载', () => { void refreshReferrals(); }, 'button secondary'));
    $('referralContent').replaceChildren(message);
  }
}

function updatePurchaseTotal() {
  const quantity = Number($("pointsPurchaseQuantity").value);
  const valid = Number.isInteger(quantity) && quantity > 0 && quantity <= 10000;
  const total = valid ? quantity * unitPointsCost : 0;
  $("pointsPurchaseTotal").textContent = valid ? `合计 ${total.toLocaleString("zh-CN")} 积分 · 当前可用 ${profilePoints} 积分` : "请输入 1～10000 的整数次数";
  $("pointsPurchaseSubmit").disabled = purchaseBusy || !valid || total > profilePoints;
  $("pointsPurchaseSubmit").textContent = valid && total > profilePoints ? "积分不足" : "确认购买";
}

function renderPointsHistory(records) {
  const labels = { initial: "新用户初始积分", admin_adjust: "管理员调整", redemption: "卡密兑换", checkin_reward: "每日训练连续签到", coding_checkin: "算法带刷连续签到", question_contribution: "题库贡献奖励", coding_contribution: "算法投稿奖励", leaderboard_reward: "周榜奖励", ranking_award: "周榜奖励", contest_reward: "上机考试排名奖励", purchase_interview: "购买模拟面试次数", course_purchase: "课程积分购买", package_gift_reversal: "套餐积分回收", admin: "管理员调整" };
  if (!records.length) {
    $("pointsHistory").replaceChildren(emptyState("还没有积分记录", "签到、榜单奖励和卡密兑换获得积分后，可在这里查看收支。", "◇"));
    return;
  }
  const list = el("div", "", "points-history-list");
  for (const record of records) {
    const row = el("article", "", "points-history-row");
    const copy = el("div");
    copy.append(el("strong", labels[record.kind] || "积分变动"), el("p", `${dateTime(record.created)} · 余额 ${record.balance_after} 积分`));
    row.append(copy, el("strong", `${record.delta > 0 ? "+" : ""}${record.delta} 积分`, record.delta > 0 ? "points-income" : "points-expense"));
    list.append(row);
  }
  $("pointsHistory").replaceChildren(list);
}

export function setupCredits() {
  setupAccountSettings();
  $("interviewPointsCost").addEventListener("input", () => { pointsSettingsDirty = true; });
  $("pointsSettingsForm").addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const value = $("interviewPointsCost").value;
      await api("/admin/credit-settings", { method: "PATCH", body: JSON.stringify({ interview_points_cost: Number(value) }) });
      pointsSettingsDirty = $("interviewPointsCost").value !== value;
      notify("积分购买规则已更新，后续购买立即生效。");
    }, event.submitter);
  });
  $("pointsRewardRulesForm").addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const form = event.currentTarget;
      const payload = Object.fromEntries(['invite_signup_points', 'training_checkin_points_per_week', 'coding_checkin_points_per_week', 'training_questions_per_reward', 'training_contribution_points', 'coding_questions_per_reward', 'coding_contribution_points'].map(key => [key, Number(form.elements.namedItem(key).value)]));
      payload.leaderboard_rewards = [1, 2, 3].map(index => Number(form.elements.namedItem(`leaderboard_${index}`).value));
      payload.contest_rewards = [1, 2, 3].map(index => Number(form.elements.namedItem(`contest_${index}`).value));
      await api('/admin/credit-settings', { method: 'PATCH', body: JSON.stringify(payload) });
      notify('积分奖励规则已更新，仅影响后续获得的奖励。');
      await refreshVouchers();
    }, event.submitter);
  });
  $("deleteVoucherPackage").addEventListener("click", event => run(async () => {
    const item = packageOptions.find(value => value.id === voucherPackage);
    if (!item || item.deleted) return;
    if (!await confirmAction(`删除「${money(item.price_fen)} / ${item.credits} 积分」套餐会同时永久删除该套餐下的全部卡密记录。未兑换卡密将立即失效，兑换历史也会删除；已经到账的积分不会退回。此操作不可撤销。`, { title: "删除套餐及全部卡密？", confirmText: "确认永久删除", danger: true })) return;
    await api(`/admin/voucher-packages/${encodeURIComponent(item.id)}`, { method: "DELETE" });
    notify("套餐及该套餐下的卡密记录已永久删除。");
    try { await refreshVouchers(); }
    catch { notify("套餐及卡密已删除，但列表刷新失败，请重新加载确认状态。", "error"); }
  }, event.currentTarget));
  $("pointsPurchaseQuantity").addEventListener("input", () => {
    if (purchaseQuantity !== Number($("pointsPurchaseQuantity").value)) purchaseRequestKey = null;
    $("pointsPurchaseError").hidden = true;
    updatePurchaseTotal();
  });
  $("pointsPurchaseForm").addEventListener("submit", event => {
    event.preventDefault();
    if (purchaseBusy || $("pointsPurchaseSubmit").disabled) return;
    const quantity = Number($("pointsPurchaseQuantity").value), expectedCost = unitPointsCost, token = state.token;
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > 10000 || quantity * expectedCost > profilePoints) return;
    purchaseBusy = true;
    $("pointsPurchaseQuantity").disabled = true;
    void run(async () => {
      $("pointsPurchaseError").hidden = true;
      if (!await confirmAction(`使用 ${quantity * expectedCost} 积分购买 ${quantity} 次模拟面试。兑换成功后，次数会立即加入账户。`, { title: "确认积分购买", confirmText: "确认购买" })) return;
      if (token !== state.token || $("interview").hidden) return;
      if (purchaseToken !== token || purchaseQuantity !== quantity) purchaseRequestKey = null;
      purchaseToken = token;
      purchaseQuantity = quantity;
      purchaseRequestKey ||= crypto.randomUUID();
      try {
        const result = await api("/profile/purchases", { method: "POST", body: JSON.stringify({ product: "interview", quantity, idempotency_key: purchaseRequestKey, expected_unit_cost: expectedCost }) });
        if (token !== state.token) return;
        purchaseRequestKey = null;
        notify(result.already_purchased ? "该笔购买已完成，已更新余额。" : `购买成功，已增加 ${quantity} 次模拟面试。`);
        try {
          await refreshInterviewShop();
        } catch { notify("购买已成功，余额刷新失败，请重新进入模拟面试页面查看。", "error"); }
      } catch (error) {
        if (token !== state.token) return;
        $("pointsPurchaseError").textContent = error.message;
        $("pointsPurchaseError").hidden = false;
        if (error.status === 409) { purchaseRequestKey = null; await refreshInterviewShop(); }
      }
    }, event.submitter).finally(() => {
      purchaseBusy = false;
      $("pointsPurchaseQuantity").disabled = false;
      updatePurchaseTotal();
    });
  });
  $("defaultPoints").addEventListener("input", () => { defaultPointsDirty = true; });
  $("voucherPackageForm").addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const value = $("packagePrice").value;
      if (!/^\d+(\.\d{1,2})?$/.test(value)) throw new Error("金额最多保留两位小数");
      const [yuan, fraction = ""] = value.split(".");
      const price_fen = Number(yuan) * 100 + Number(fraction.padEnd(2, "0"));
      const result = await api("/admin/voucher-packages", { method: "POST", body: JSON.stringify({ price_fen, credits: Number($("packageCredits").value) }) });
      voucherPackage = result.id; voucherPage = 1;
      $("voucherBatch").value = ""; $("voucherSearch").value = ""; $("voucherStatus").value = "unused";
      $("voucherGeneratePackage").replaceChildren();
      $("voucherPackageForm").reset();
      notify("新套餐已添加，可以生成卡密了。");
      try { await refreshVouchers(); }
      catch { notify("新套餐已添加，但列表刷新失败。请点击重新加载；不要重复添加。", "error"); }
    }, event.submitter);
  });
  $("defaultPointsForm").addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const value = $("defaultPoints").value;
      await api("/admin/credit-settings", { method: "PATCH", body: JSON.stringify({ default_points: Number(value) }) });
      defaultPointsDirty = $("defaultPoints").value !== value;
      notify("新用户初始积分已更新；后台创建和邮箱注册均生效，现有用户积分不变。");
    }, event.submitter);
  });
  $("voucherGenerateForm").addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      const selected = $("voucherGeneratePackage").value;
      const cards = await api("/admin/vouchers", { method: "POST", body: JSON.stringify({ package: selected, count: Number($("voucherCount").value) }) });
      voucherPackage = selected; voucherPage = 1;
      $("voucherStatus").value = "unused"; $("voucherSearch").value = ""; $("voucherBatch").value = cards[0].batch;
      notify(`已生成 ${cards.length} 张新卡密，当前仅展示本批次，可直接导出。`);
      try { await refreshVouchers(); }
      catch { notify(`已生成 ${cards.length} 张卡密，但列表刷新失败。请点击重新加载；不要重复生成。`, "error"); }
    }, event.submitter);
  });
  for (const id of ["voucherSearch", "voucherBatch"]) $(id).addEventListener("input", () => {
    voucherPage = 1;
    voucherRequest++;
    clearTimeout(voucherSearchTimer);
    voucherLoading();
    voucherSearchTimer = setTimeout(() => run(refreshVouchers), 250);
  });
  $("voucherStatus").addEventListener("change", () => { voucherPage = 1; run(refreshVouchers); });
  $("clearVoucherFilters").addEventListener("click", () => {
    $("voucherSearch").value = ""; $("voucherBatch").value = ""; $("voucherStatus").value = "unused"; voucherPage = 1; run(refreshVouchers);
  });
  $("voucherPrevious").addEventListener("click", () => { voucherPage--; run(refreshVouchers); });
  $("voucherNext").addEventListener("click", () => { voucherPage++; run(refreshVouchers); });
  $("exportVouchers").addEventListener("click", event => run(async () => {
    const status = $("voucherStatus").value;
    if (status !== "unused" && !await confirmAction("当前导出范围可能包含已兑换卡密，不能用于商品上架。若用于联动小铺发货，请取消并选择「未兑换」。是否仍要导出用于核对？", { title: "导出包含已兑换卡密的记录？", confirmText: "仅用于核对，继续导出" })) return;
    const query = new URLSearchParams({ package: voucherPackage, status, q: $("voucherSearch").value.trim(), batch: $("voucherBatch").value.trim() });
    const response = await fetch(`/api/admin/vouchers/export?${query}`, { headers: { Authorization: `Bearer ${state.token}` } });
    if (!response.ok) throw new Error("卡密导出失败，请重新登录后重试");
    const value = await response.text();
    if (!value.trim()) throw new Error("当前筛选条件下没有可导出的卡密");
    download(value, `vouchers-${voucherPackage}-${$("voucherStatus").value}-${$("voucherBatch").value.trim() || "all"}.txt`);
    notify("已导出卡密文件，每行一张卡密，可上传到联动小铺。");
  }, event.currentTarget));
  $("redeemForm").addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      $("redeemError").hidden = true;
      let result;
      try {
        result = await api("/profile/redeem", { method: "POST", body: JSON.stringify({ code: $("redeemCode").value }) });
        $("redeemCode").value = "";
      } catch (error) {
        $("redeemError").textContent = error.message;
        $("redeemError").hidden = false;
        return;
      }
      try {
        await refreshProfile();
        notify(`兑换成功，当前可用 ${result.points} 积分。可前往模拟面试页面兑换面试次数。`);
      } catch {
        notify("兑换已成功，但余额刷新失败。请重新加载个人主页确认积分；不要重复兑换。", "error");
      }
    }, event.submitter);
  });
}
