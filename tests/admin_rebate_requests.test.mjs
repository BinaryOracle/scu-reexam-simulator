import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const html = await readFile(new URL('../app/static/index.html', import.meta.url), 'utf8');
const admin = await readFile(new URL('../app/static/package-interests.js', import.meta.url), 'utf8');
const credits = await readFile(new URL('../app/static/credits.js', import.meta.url), 'utf8');

test('contact-clearing fix invalidates the cached application entry point and module', async () => {
  assert.match(html, /app\.js\?v=20261206-contact-clear-v2/);
  assert.match(await readFile(new URL('../app/static/app.js', import.meta.url), 'utf8'),
    /package-interests\.js\?v=20261206-contact-clear-v2/);
});

test('package management places a deletable rebate-request list after purchase enquiries', () => {
  const purchaseTab = html.indexOf('id="packageInterestsTab"');
  const rebateTab = html.indexOf('id="packageRebateRequestsTab"');
  assert.ok(purchaseTab >= 0 && rebateTab > purchaseTab);
  assert.match(html, /id="packageRebateRequestsPanel" hidden/);
  assert.match(html, /id="packageRebateRequestSearch"/);
  assert.match(html, /id="packageRebateRequestStatus"/);
  assert.match(html, /id="refreshPackageRebateRequests"/);
  assert.match(html, /id="packageRebateRequestsContent"/);
  assert.match(admin, /\/admin\/rebate-requests\?/);
  assert.match(admin, /\/admin\/rebate-requests\/\$\{item\.id\}/);
  assert.match(admin, /删除返利请求/);
  assert.match(admin, /renderPagination\(pager, rebateRequestPage/);
});

test('purchase and rebate contact updates distinguish unchanged details and existing requests', () => {
  assert.match(admin, /联系方式没有变化，无需重复更新/);
  assert.match(admin, /购买意向中的联系方式已更新/);
  assert.match(credits, /更新返利申请联系方式/);
  assert.match(credits, /联系方式没有变化，无需重复更新/);
  assert.match(credits, /返利申请中的联系方式已更新/);
  assert.match(credits, /微信手机号/);
  assert.match(credits, /wechat_id: idValue, wechat_mobile: mobileValue/);
  assert.doesNotMatch(credits, /rebate_contact_type/);
});

test('purchase interest form collects and renders both WeChat contacts independently', () => {
  assert.match(admin, /wechatId/);
  assert.match(admin, /wechatMobile/);
  assert.match(admin, /contactValue\('微信号', item\.wechat_id\)/);
  assert.match(admin, /contactValue\('微信手机号', item\.wechat_mobile\)/);
  assert.match(admin, /contactValue\('飞书手机号', item\.feishu_mobile\)/);
  assert.match(admin, /contactValue\('微信号', item\.wechat_id\)/);
  assert.doesNotMatch(admin, /wechat_contact_type/);
});
