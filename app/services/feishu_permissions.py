"""Grant Feishu document collaborators using server-side credentials and the Drive API."""
import hashlib
import hmac
import os
import re
import threading
import time
import uuid
import httpx
from app.services.package_benefits import resource_location
from app.services import feishu_settings, feishu_oauth

TOKEN_URL = 'https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal'
USER_LOOKUP_URL = 'https://open.feishu.cn/open-apis/contact/v3/users/batch_get_id'
USER_CREATE_URL = 'https://open.feishu.cn/open-apis/contact/v3/users'
USER_INFO_URL = 'https://open.feishu.cn/open-apis/contact/v3/users/{user_id}'
API_URL = 'https://open.feishu.cn/open-apis/drive/v1/permissions/{token}/members'
CHATS_URL = 'https://open.feishu.cn/open-apis/im/v1/chats'
CHAT_MEMBERS_URL = 'https://open.feishu.cn/open-apis/im/v1/chats/{chat_id}/members'
TENANT_USER_URL = 'https://open.feishu.cn/open-apis/contact/v3/users/{user_id}'
_lock = threading.Lock()
_cached_token = ''
_token_expires = 0.0
_cached_credentials_fingerprint = ''


class GrantError(RuntimeError):
    """A safe, actionable error returned to an administrator for a failed grant."""


class TransientGrantError(GrantError):
    """A temporary provider or network failure that the background worker can retry."""


class PendingAcceptance(GrantError):
    """An organization invitation exists but the user has not accepted it yet."""

    def __init__(self, user_id):
        self.user_id = user_id
        super().__init__('飞书组织邀请已发送')


class ExistingTenantMember(GrantError):
    """The contact exists in this tenant and must be resolved instead of recreated."""


def clear_token_cache():
    """Clear process-local application token cache for deterministic tests."""
    global _cached_token, _token_expires, _cached_credentials_fingerprint
    with _lock:
        _cached_token = ''
        _token_expires = 0.0
        _cached_credentials_fingerprint = ''


def _invalidate_application_token(token_value):
    """Invalidate only the rejected token, preserving a newer concurrent refresh."""
    global _cached_token, _token_expires, _cached_credentials_fingerprint
    with _lock:
        if _cached_token == token_value:
            _cached_token = ''
            _token_expires = 0.0
            _cached_credentials_fingerprint = ''


def _client():
    """Create a short-timeout client without ambient proxy or redirect behavior."""
    return httpx.Client(timeout=httpx.Timeout(15.0, connect=5.0), follow_redirects=False, trust_env=False)


def _application_token():
    global _cached_token, _token_expires, _cached_credentials_fingerprint
    with _lock:
        configured = feishu_settings.credentials()
        app_id, secret = configured['app_id'], configured['app_secret']
        if not app_id or not secret:
            raise GrantError('未配置飞书访问凭据：请设置 FEISHU_APP_ID 与 FEISHU_APP_SECRET，或提供 FEISHU_USER_ACCESS_TOKEN')
        credentials_fingerprint = hashlib.sha256(f'{app_id}\0{secret}'.encode()).hexdigest()
        if (_cached_token and _cached_credentials_fingerprint == credentials_fingerprint
                and _token_expires > time.time() + 60):
            return _cached_token
        _cached_token = ''
        _token_expires = 0.0
        _cached_credentials_fingerprint = ''
        try:
            with _client() as client:
                response = client.post(TOKEN_URL, json={'app_id': app_id, 'app_secret': secret})
                data = response.json()
        except (httpx.HTTPError, ValueError):
            raise TransientGrantError('获取飞书应用访问令牌时遇到临时网络错误') from None
        if not isinstance(data, dict):
            raise GrantError('获取飞书应用访问令牌失败：响应格式异常')
        if not response.is_success or data.get('code') != 0 or not isinstance(data.get('tenant_access_token'), str) or not data['tenant_access_token']:
            if response.status_code == 429 or response.status_code >= 500:
                raise TransientGrantError(f'飞书应用令牌接口暂时不可用（HTTP {response.status_code}）')
            raise GrantError(f'获取飞书应用访问令牌失败（HTTP {response.status_code}，错误码 {_safe_code(response)}）')
        _cached_token = data['tenant_access_token']
        _token_expires = time.time() + max(int(data.get('expire', 7200)) - 120, 60)
        _cached_credentials_fingerprint = credentials_fingerprint
        return _cached_token


def _safe_code(response):
    try:
        data = response.json()
    except ValueError:
        return '未知'
    code = data.get('code') if isinstance(data, dict) else None
    return str(code) if type(code) is int else '未知'


def _safe_log_id(response):
    """Return a provider request identifier without exposing response content."""
    try:
        data = response.json()
    except ValueError:
        return ''
    error = data.get('error') if isinstance(data, dict) else None
    log_id = error.get('log_id') if isinstance(error, dict) else None
    return log_id if isinstance(log_id, str) and re.fullmatch(r'[A-Za-z0-9_-]{8,80}', log_id) else ''


def list_chats():
    """Return group IDs and names visible to the configured Feishu bot."""
    token_value = _application_token()
    chats, page_token, seen_tokens = {}, '', set()
    while True:
        params = {'page_size': 100}
        if page_token:
            params['page_token'] = page_token
        try:
            with _client() as client:
                response = client.get(CHATS_URL, params=params,
                                      headers={'Authorization': f'Bearer {token_value}'})
                data = response.json()
        except (httpx.HTTPError, ValueError):
            raise TransientGrantError('读取飞书群列表时遇到临时网络错误') from None
        if not isinstance(data, dict):
            raise GrantError('飞书群列表响应格式异常，请稍后重试')
        if not response.is_success or data.get('code') != 0:
            code = _safe_code(response)
            if response.status_code == 429 or response.status_code >= 500:
                raise TransientGrantError(f'飞书群列表暂时不可用（HTTP {response.status_code}）')
            if code == '232025':
                raise GrantError('飞书机器人能力尚未启用，请启用机器人并发布应用版本后重试')
            if code == '99991672':
                raise GrantError('飞书应用缺少群信息读取权限，请开通应用身份权限并发布应用版本')
            raise GrantError(f'读取飞书群列表失败（HTTP {response.status_code}，错误码 {code}）')
        result = data.get('data')
        items = result.get('items') if isinstance(result, dict) else None
        if not isinstance(items, list):
            raise GrantError('飞书群列表响应格式异常，请稍后重试')
        for item in items:
            if isinstance(item, dict) and isinstance(item.get('chat_id'), str) and isinstance(item.get('name'), str):
                chats[item['chat_id']] = {'chat_id': item['chat_id'], 'name': item['name']}
        if not result.get('has_more'):
            return list(chats.values())
        next_token = result.get('page_token')
        if not isinstance(next_token, str) or not next_token or next_token in seen_tokens:
            raise GrantError('飞书群列表分页响应异常，请稍后重试')
        seen_tokens.add(next_token)
        page_token = next_token


def _resolve_mobile(mobile):
    """Resolve a visible contact using the configured application's tenant token."""
    token_value = _application_token()
    try:
        with _client() as client:
            response = client.post(USER_LOOKUP_URL, params={'user_id_type': 'open_id'},
                                   headers={'Authorization': f'Bearer {token_value}'}, json={'mobiles': [mobile]})
            data = response.json()
    except (httpx.HTTPError, ValueError):
        raise TransientGrantError('通过手机号定位飞书用户时遇到临时网络错误') from None
    if not isinstance(data, dict):
        raise GrantError('飞书手机号查询响应格式异常，请稍后重试')
    if not response.is_success or data.get('code') != 0:
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientGrantError(f'飞书手机号查询暂时不可用（HTTP {response.status_code}）')
        raise GrantError('飞书手机号查询失败，请为应用开通 contact:user.id:readonly 权限并配置通讯录数据范围'
                         f'（错误码 {_safe_code(response)}）')
    result = data.get('data')
    users = result.get('user_list') if isinstance(result, dict) else None
    if not isinstance(users, list):
        raise GrantError('飞书手机号查询响应格式异常，请稍后重试')
    if not users:
        raise LookupError('未找到该手机号对应的可授权飞书用户')
    if len(users) != 1:
        raise GrantError('飞书手机号查询返回的匹配成员数量异常，请检查手机号及应用通讯录范围')
    if not isinstance(users[0], dict):
        raise GrantError('飞书手机号查询响应格式异常，请稍后重试')
    user_id = users[0].get('user_id')
    if user_id is None:
        raise LookupError('手机号查询没有返回组织成员 user_id；该手机号可能尚未加入当前组织')
    if not isinstance(user_id, str) or not re.fullmatch(r'ou_[A-Za-z0-9_-]+', user_id):
        raise GrantError('飞书手机号查询返回了无效用户标识；请检查通讯录数据范围与用户 ID 权限')
    return user_id


def _create_member(mobile, name, email=None, config=None):
    """Invite a phone owner into the configured organization using its app identity."""
    config = config or email
    name = name or mobile[-4:]
    app_secret = feishu_settings.credentials()['app_secret']
    client_token = str(uuid.UUID(bytes=hmac.new(app_secret.encode(), mobile.encode(), hashlib.sha256).digest()[:16]))
    try:
        invitation_mobile = f'+86{mobile}' if re.fullmatch(r'1\d{10}', mobile) else mobile
        payload = {'name': name, 'mobile': invitation_mobile,
                   'department_ids': [config['department_id']], 'employee_type': config['employee_type']}
        for attempt in range(2):
            token_value = _application_token()
            with _client() as client:
                response = client.post(USER_CREATE_URL, params={'user_id_type': 'open_id',
                                                                'department_id_type': config.get('department_id_type', 'open_department_id'),
                                                                'client_token': client_token},
                                       headers={'Authorization': f'Bearer {token_value}'}, json=payload)
                data = response.json()
            if _safe_code(response) != '40004' or attempt == 1:
                break
            _invalidate_application_token(token_value)
    except (httpx.HTTPError, ValueError):
        raise TransientGrantError('发送飞书组织邀请时遇到临时网络错误') from None
    user = data.get('data', {}).get('user') if isinstance(data, dict) else None
    user_id = user.get('user_id') if isinstance(user, dict) else None
    if not response.is_success or not isinstance(data, dict) or data.get('code') != 0:
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientGrantError(f'飞书组织邀请暂时不可用（HTTP {response.status_code}）')
        code = _safe_code(response)
        log_id = _safe_log_id(response)
        diagnostic = f'，请求日志 ID {log_id}' if log_id else ''
        if code in ('41001', '41053'):
            reason = '手机号已被当前组织成员使用' if code == '41001' else '用户已存在于当前组织'
            raise ExistingTenantMember(f'{reason}，系统将重新查询成员 ID；若仍查不到，请检查应用通讯录范围和 user_id 字段权限'
                                       f'（错误码 {code}{diagnostic}）')
        if code == '41002':
            raise GrantError(f'该邮箱已被当前组织的其他成员使用，请确认接收人邮箱是否正确（错误码 {code}{diagnostic}）')
        if code == '41003':
            raise GrantError(f'手机号与邮箱分别绑定了不同的飞书账号，飞书无法将两者合并；请核实后仅使用同一账号的联系方式（错误码 {code}{diagnostic}）')
        if code == '41004':
            raise GrantError(f'飞书拒绝该手机号格式，请按国家区号格式填写（错误码 {code}{diagnostic}）')
        if code == '41007' or code == '41008':
            raise GrantError(f'飞书组织成员席位已满，无法发送邀请；请管理员扩容或清理成员（错误码 {code}{diagnostic}）')
        if code == '40004':
            raise GrantError(f'飞书拒绝在所选部门创建成员；系统已刷新应用令牌并重试一次，仍失败。'
                             f'请核对企业租户、部门是否存在且可用、应用通讯录权限范围及部门 ID 类型（错误码 {code}{diagnostic}）')
        if code == '40001':
            raise GrantError('飞书拒绝创建组织成员：请求参数校验失败。请核对部门 ID 与部门 ID 类型、成员类型编号、手机号格式及必填字段'
                             f'（错误码 {code}{diagnostic}）')
        raise GrantError(f'发送飞书组织邀请失败，请检查 contact:contact 权限、部门范围与席位配置'
                         f'（错误码 {code}{diagnostic}）')
    if not isinstance(user_id, str) or not re.fullmatch(r'ou_[A-Za-z0-9_-]+', user_id):
        try:
            user_id = _resolve_mobile(mobile)
        except LookupError:
            raise TransientGrantError('飞书已受理组织邀请，但暂未返回邀请标识；系统将安全重试相同邀请') from None
        if not re.fullmatch(r'ou_[A-Za-z0-9_-]+', user_id):
            raise GrantError('飞书组织邀请已处理，但手机号查询未返回有效成员标识；请检查通讯录权限')
    return user_id


def _require_active_member(user_id):
    token_value = _application_token()
    try:
        with _client() as client:
            response = client.get(USER_INFO_URL.format(user_id=user_id), params={'user_id_type': 'open_id'},
                                  headers={'Authorization': f'Bearer {token_value}'})
            data = response.json()
    except (httpx.HTTPError, ValueError):
        raise TransientGrantError('查询飞书组织邀请状态时遇到临时网络错误') from None
    user = data.get('data', {}).get('user') if isinstance(data, dict) else None
    status = user.get('status') if isinstance(user, dict) else None
    if not response.is_success or not isinstance(data, dict) or data.get('code') != 0 or not isinstance(status, dict):
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientGrantError(f'飞书成员状态接口暂时不可用（HTTP {response.status_code}）')
        raise GrantError('无法确认飞书成员是否已接受邀请，请为应用开通 contact:user.employee:readonly 或其他成员状态读取权限后重试')
    if status.get('is_activated') is not True:
        raise PendingAcceptance(user_id)


def is_chat_member(chat_id, user_id):
    """Read actual chat membership; unavailable or malformed results raise GrantError."""
    token_value = _application_token()
    page_token, seen = '', set()
    while True:
        params = {'member_id_type': 'open_id', 'page_size': 100}
        if page_token:
            params['page_token'] = page_token
        try:
            with _client() as client:
                response = client.get(CHAT_MEMBERS_URL.format(chat_id=chat_id), params=params,
                                      headers={'Authorization': f'Bearer {token_value}'})
                body = response.json()
        except (httpx.HTTPError, ValueError):
            raise TransientGrantError('核实飞书群成员时遇到临时网络错误，将自动重试') from None
        if not response.is_success or not isinstance(body, dict) or body.get('code') != 0:
            if response.status_code == 429 or response.status_code >= 500:
                raise TransientGrantError('飞书群成员查询暂时不可用，将自动重试')
            raise GrantError(f'无法核实群成员，请检查应用的群成员读取权限及机器人是否在群内（错误码 {_safe_code(response)}）')
        data = body.get('data')
        if not isinstance(data, dict) or not isinstance(data.get('items'), list) or type(data.get('has_more')) is not bool:
            raise GrantError('飞书群成员响应格式异常，无法核实入群状态')
        for item in data['items']:
            if not isinstance(item, dict) or not isinstance(item.get('member_id'), str):
                raise GrantError('飞书群成员响应格式异常，无法核实入群状态')
            if item['member_id'] == user_id:
                return True
        if not data['has_more']:
            return False
        page_token = data.get('page_token')
        if not isinstance(page_token, str) or not page_token or page_token in seen:
            raise GrantError('飞书群成员分页响应异常，无法核实入群状态')
        seen.add(page_token)


def add_chat_member(chat_id, user_id):
    """Add an activated organization member using the connected administrator identity."""
    if (not isinstance(chat_id, str) or not re.fullmatch(r'oc_[A-Za-z0-9_-]{1,200}', chat_id)
            or not isinstance(user_id, str) or not re.fullmatch(r'ou_[A-Za-z0-9_-]+', user_id)):
        raise GrantError('飞书群聊或成员标识无效，请刷新群列表后重试')
    try:
        user_token = feishu_oauth.access_token()
    except feishu_oauth.OAuthError as error:
        raise GrantError(str(error)) from None
    if not user_token:
        raise GrantError('尚未连接飞书管理员账号。请在「系统设置」连接有权管理目标群聊的账号，并授权群成员管理权限后重试')
    token_value = user_token
    try:
        with _client() as client:
            response = client.post(CHAT_MEMBERS_URL.format(chat_id=chat_id),
                                   params={'member_id_type': 'open_id'},
                                   headers={'Authorization': f'Bearer {token_value}'},
                                   json={'id_list': [user_id]})
            data = response.json()
    except (httpx.HTTPError, ValueError):
        raise TransientGrantError('添加飞书群成员时遇到临时网络错误') from None
    if not isinstance(data, dict):
        raise GrantError('飞书添加群成员响应格式异常，请稍后重试')
    if not response.is_success or data.get('code') != 0:
        code = _safe_code(response)
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientGrantError(f'飞书添加群成员暂时不可用（HTTP {response.status_code}）')
        if code == '232025':
            raise GrantError('飞书机器人能力尚未启用，请启用机器人并发布应用版本后重试')
        if code == '99991672':
            raise GrantError('飞书管理员授权缺少群成员管理权限。请在开发者后台开通 im:chat.members:write_only 并重新连接账号')
        if code == '232024':
            raise GrantError('飞书管理员账号与目标用户没有协作权限（错误码 232024）。'
                             '请确认该管理员账号能在飞书客户端中将此用户添加到该群')
        raise GrantError(f'添加飞书群成员失败（HTTP {response.status_code}，错误码 {code}）')
    result = data.get('data', {})
    if not isinstance(result, dict) or any(result.get(key) for key in (
            'invalid_id_list', 'not_existed_id_list', 'pending_approval_id_list')):
        raise GrantError('飞书未确认成员添加成功，请检查成员身份、群管理策略或入群审批设置')


def remove_chat_member(chat_id, user_id):
    """Remove a member from a package chat with the connected administrator identity."""
    if (not isinstance(chat_id, str) or not re.fullmatch(r'oc_[A-Za-z0-9_-]{1,200}', chat_id)
            or not isinstance(user_id, str) or not re.fullmatch(r'ou_[A-Za-z0-9_-]+', user_id)):
        raise GrantError('飞书群聊或成员标识无效，无法移除套餐成员')
    if not is_chat_member(chat_id, user_id):
        return
    try:
        user_token = feishu_oauth.access_token()
    except feishu_oauth.OAuthError as error:
        raise GrantError(str(error)) from None
    if not user_token:
        raise GrantError('尚未连接飞书管理员账号，无法移除套餐群成员')
    try:
        with _client() as client:
            response = client.request('DELETE', CHAT_MEMBERS_URL.format(chat_id=chat_id),
                                      params={'member_id_type': 'open_id'},
                                      headers={'Authorization': f'Bearer {user_token}'},
                                      json={'id_list': [user_id]})
            data = response.json()
    except (httpx.HTTPError, ValueError):
        raise TransientGrantError('移除飞书群成员时遇到临时网络错误，将自动重试') from None
    if not isinstance(data, dict):
        raise GrantError('飞书移除群成员响应格式异常，请稍后重试')
    if not response.is_success or data.get('code') != 0:
        code = _safe_code(response)
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientGrantError(f'飞书移除群成员暂时不可用（HTTP {response.status_code}）')
        if code == '99991672':
            raise GrantError('飞书管理员授权缺少群成员管理权限，请重新连接并授权 im:chat.members:write_only')
        if code == '232027' and not is_chat_member(chat_id, user_id):
            return
        if code == '232027':
            raise GrantError('飞书拒绝移除该群成员（错误码 232027）：成员 ID 列表中没有有效成员；'
                             '系统已核实该用户仍在群里，请确认目标用户身份和群成员权限')
        raise GrantError(f'移除飞书群成员失败（HTTP {response.status_code}，错误码 {code}）')
    result = data.get('data')
    if isinstance(result, dict) and any(result.get(key) for key in ('invalid_id_list', 'not_existed_id_list')):
        invalid = result.get('invalid_id_list') or []
        missing = result.get('not_existed_id_list') or []
        if user_id in invalid:
            raise GrantError('飞书没有确认群成员已移除，请检查成员身份和群管理权限')
        if user_id in missing:
            return


def remove_tenant_user(user_id):
    """Remove a package-only Feishu member from the tenant using the application identity."""
    if not isinstance(user_id, str) or not re.fullmatch(r'ou_[A-Za-z0-9_-]+', user_id):
        raise GrantError('飞书成员标识无效，无法移出组织')
    token_value = _application_token()
    try:
        with _client() as client:
            response = client.request('DELETE', TENANT_USER_URL.format(user_id=user_id),
                                      params={'user_id_type': 'open_id'},
                                      headers={'Authorization': f'Bearer {token_value}'}, json={})
            data = response.json()
    except (httpx.HTTPError, ValueError):
        raise TransientGrantError('移出飞书组织时遇到临时网络错误，将自动重试') from None
    if not isinstance(data, dict):
        raise GrantError('飞书移出组织响应格式异常，请稍后重试')
    if not response.is_success or data.get('code') != 0:
        code = _safe_code(response)
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientGrantError(f'飞书通讯录暂时不可用（HTTP {response.status_code}）')
        if code in ('99991672', '99991663'):
            raise GrantError('飞书应用缺少 contact:contact 权限或通讯录数据范围未覆盖用户所在部门')
        raise GrantError(f'移出飞书组织失败（HTTP {response.status_code}，错误码 {code}）')


def invite_user(recipient):
    """Send a Feishu organization invitation by phone without granting document access."""
    if not isinstance(recipient, dict) or recipient.get('member_type') != 'mobile':
        raise GrantError('飞书组织邀请需要填写用户绑定的手机号')
    mobile = recipient.get('member_id', '')
    if not isinstance(mobile, str) or not re.fullmatch(r'(?:1\d{10}|\+[1-9]\d{6,14})', mobile):
        raise GrantError('请输入 11 位手机号或含国际区号的手机号')
    try:
        user_id = _resolve_mobile(mobile)
    except LookupError:
        onboarding = feishu_settings.onboarding()
        if not onboarding['enabled']:
            raise GrantError('尚未开启飞书组织邀请，请检查后台飞书设置') from None
        try:
            user_id = _create_member(mobile, recipient.get('name'), config=onboarding)
        except ExistingTenantMember as error:
            try:
                user_id = _resolve_mobile(mobile)
            except LookupError:
                raise error from None
        return {'status': 'invited', 'user_id': user_id}
    return {'status': 'already_member', 'user_id': user_id}


def grant(resource, recipient):
    """Grant a Feishu resource directly; package invitations use invite_user instead."""
    if not isinstance(resource, dict) or not isinstance(recipient, dict):
        raise GrantError('飞书授权配置无效，请检查套餐权益')
    try:
        resource_type, token = resource_location(resource['url'])
        member_type, member_id = recipient['member_type'], recipient['member_id']
        if member_type not in ('email', 'mobile', 'openid') or not member_id:
            raise ValueError
        if member_type == 'mobile' and not re.fullmatch(r'(?:1\d{10}|\+[1-9]\d{6,14})', member_id):
            raise ValueError
        permission = resource['permission']
        if permission not in ('view', 'edit', 'full_access'):
            raise ValueError
    except (KeyError, ValueError, TypeError):
        raise GrantError('飞书授权配置无效，请检查资源链接、授权对象和权限级别') from None
    if member_type == 'mobile':
        invited_user_id = recipient.get('invited_user_id')
        if invited_user_id:
            if not re.fullmatch(r'ou_[A-Za-z0-9_-]+', invited_user_id):
                raise GrantError('飞书组织邀请记录无效，请在后台检查后重试')
            _require_active_member(invited_user_id)
            member_id = invited_user_id
        else:
            try:
                member_id = _resolve_mobile(member_id)
            except LookupError:
                onboarding = feishu_settings.onboarding()
                if not onboarding['enabled']:
                    raise GrantError('未找到可授权的组织成员 ID；请先开启组织邀请，或确认目标用户已加入当前组织') from None
                try:
                    member_id = _create_member(member_id, recipient.get('name'), onboarding)
                except ExistingTenantMember as error:
                    try:
                        member_id = _resolve_mobile(member_id)
                    except LookupError:
                        raise error from None
                _require_active_member(member_id)
            else:
                _require_active_member(member_id)
        return {'status': 'granted_via_group'}
    try:
        token_value = feishu_oauth.access_token() or os.getenv('FEISHU_USER_ACCESS_TOKEN', '') or _application_token()
    except feishu_oauth.OAuthError as error:
        raise GrantError(str(error)) from None
    try:
        with _client() as client:
            response = client.post(API_URL.format(token=token), params={'type': resource_type},
                                   headers={'Authorization': f'Bearer {token_value}'},
                                   json={'member_type': member_type, 'member_id': member_id,
                                         'perm': permission, 'type': 'user'})
    except httpx.HTTPError:
        raise TransientGrantError('飞书文档授权请求遇到临时网络错误；系统将安全重试相同的授权') from None
    code = _safe_code(response)
    if not response.is_success or code != '0':
        if response.status_code == 429 or response.status_code >= 500:
            raise TransientGrantError(f'飞书文档授权服务暂时不可用（HTTP {response.status_code}）')
        messages = {
            '1063001': '资源或授权对象无效，请核对飞书链接与用户邮箱/手机号',
            '1063002': '调用身份无权管理该资源；请将应用添加为文档应用，或改用有分享权限的用户令牌',
            '1063003': '资源或企业协作者策略不允许此授权，请检查资源权限设置',
            '1063004': '调用身份缺少分享权限，请在飞书分享设置中开放协作者管理',
            '1063005': '飞书资源不存在或已删除',
        }
        raise GrantError(f'{messages.get(code, "飞书未接受授权请求，请核对应用权限及资源设置")}（错误码 {code}）')
