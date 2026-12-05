import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const html = await readFile(new URL('../app/static/index.html', import.meta.url), 'utf8');
const admin = await readFile(new URL('../app/static/package-interests.js', import.meta.url), 'utf8');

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
