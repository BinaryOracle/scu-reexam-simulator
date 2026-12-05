/** Connect the shared Feishu administrator account without exposing tokens in the browser. */
import { api, state } from './api.js?v=20261122-session-guard-v1';
import { $, confirmAction, notify } from './ui.js?v=20261114-ui-v17';

export async function refreshFeishuOAuth() {
  const result = await api('/feishu/oauth/status');
  const status = $('feishuOAuthStatus');
  status.textContent = result.message;
  if (result.connected && result.refresh_expires_at) {
    status.textContent += ` · 当前续期凭据有效至 ${new Date(result.refresh_expires_at * 1000).toLocaleString('zh-CN')}`;
  }
  status.classList.toggle('form-error', result.needs_reconnect);
  $('connectFeishuOAuth').hidden = !state.user?.is_superadmin;
  $('connectFeishuOAuth').textContent = result.connected || result.needs_reconnect ? '重新连接账号' : '连接飞书账号';
  $('disconnectFeishuOAuth').hidden = !state.user?.is_superadmin || !(result.connected || result.needs_reconnect);
}

export function setupFeishuOAuth() {
  $('connectFeishuOAuth').addEventListener('click', async event => {
    const control = event.currentTarget;
    if (!await confirmAction('请先保存上方应用凭证与回调地址。接下来将前往飞书授权页面；请选择有权管理套餐资料并添加群成员的管理员账号，确认文档协作者、群成员管理和离线访问权限。', {
      title: '连接飞书管理员账号', confirmText: '前往飞书',
    })) return;
    control.disabled = true;
    try {
      const result = await api('/feishu/oauth/connect', { method: 'POST' });
      window.location.assign(result.authorization_url);
    } catch (error) {
      $('feishuOAuthStatus').textContent = error.message;
      $('feishuOAuthStatus').classList.add('form-error');
    } finally { control.disabled = false; }
  });
  $('disconnectFeishuOAuth').addEventListener('click', async event => {
    if (!await confirmAction('断开后将停止使用此账号添加文档协作者和群聊成员；已生效的权限不会被撤回。可在飞书账号的应用授权管理中撤销授权。', {
      title: '断开飞书账号连接？', confirmText: '断开连接', danger: true,
    })) return;
    const control = event.currentTarget;
    control.disabled = true;
    try {
      await api('/feishu/oauth/connection', { method: 'DELETE' });
      await refreshFeishuOAuth();
      notify('飞书账号连接已断开。');
    } catch (error) { notify(error.message); }
    finally { control.disabled = false; }
  });
}
