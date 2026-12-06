"""Capture management requests without consuming request bodies or buffering streamed responses."""
import logging
import sqlite3
import time
from urllib.parse import parse_qs

from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Match

from app.services import admin_audit
from app.services.admin_audit_actions import action_label

logger = logging.getLogger(__name__)


def _permissions(dependant):
    modules = list(getattr(dependant.call, 'audit_modules', ()))
    for child in dependant.dependencies:
        modules.extend(_permissions(child))
    return modules


def operation(route, method, params, query):
    """Classify known management routes; retain only integer object identifiers."""
    path = route.path
    modules = _permissions(route.dependant)
    if method in ('GET', 'HEAD') and (
        path.endswith('/audio') or '/pages/' in path
        or path.startswith('/api/admin/announcements/assets/')
        or path == '/api/admin/interviews/{iid}/presentation/pages/{page}'
    ):
        return None
    if path.startswith('/api/admin/operation-logs'):
        module = 'operation_logs'
    elif path.startswith('/api/admin/administrators'):
        module = 'administrators'
    elif path.startswith('/api/admin/backups'):
        module = 'system_settings'
    elif modules:
        module = modules[0]
    elif path.startswith('/api/admin'):
        module = 'management'
    elif path == '/api/logout':
        module = 'authentication'
    elif path == '/api/question-markdown/images' and method == 'POST':
        module = 'management'
    elif path == '/api/courses' and parse_qs(query).get('scope') == ['managed']:
        module = 'courses'
    elif path.startswith('/api/live/') and (
        path in ('/api/live/lessons/{lid}/start', '/api/live/lessons/{lid}/end',
                 '/api/live/lessons/{lid}/recording', '/api/live/lessons/{lid}/members/{uid}',
                 '/api/live/lessons/{lid}/materials') and method != 'GET'
        or path == '/api/live/materials/{mid}' and method == 'DELETE'
    ):
        module = 'live'
    elif path.startswith('/api/feishu/oauth/') and path.endswith(('/connect', '/connection')):
        module = 'system_settings'
    else:
        return None
    category = 'read' if method in ('GET', 'HEAD') or path.endswith('/preview') else 'mutation'
    leaf = path.rsplit('/', 1)[-1]
    names = {'reveal-password': '查看密码', 'password': '重置密码', 'username': '修改用户名',
             'export': '导出数据', 'restore': '恢复备份', 'preview': '预览内容',
             'start': '开始直播', 'end': '结束直播', 'recording': '管理课堂录制',
             'connect': '发起飞书连接', 'connection': '断开飞书连接',
             'review': '审核投稿', 'status': '调整发布状态', 'active': '调整启用状态',
             'generate': '生成内容', 'order': '调整排序', 'retry': '重试处理任务',
             'email': '修改邮箱', 'rebate': '修改返利信息', 'markdown': '编写课程文档',
             'members': '调整课堂权限'}
    action = names.get(leaf, {'GET': '查看与查询', 'HEAD': '查看与查询', 'POST': '新增或执行',
                            'PATCH': '修改', 'PUT': '保存设置', 'DELETE': '删除'}.get(method, '管理操作'))
    if leaf in ('reveal-password', 'password', 'export', 'restore') or module in ('administrators', 'system_settings') and method not in ('GET', 'HEAD'):
        category = 'sensitive'
    if module == 'authentication':
        category, action = 'authentication', '退出登录'
    elif leaf not in names:
        noun = {'users': '用户', 'administrators': '管理员', 'interview_bank': '面试题目',
                'training': '训练内容', 'coding': '带刷内容', 'courses': '课程内容',
                'live': '直播内容', 'contests': '比赛', 'announcements': '公告',
                'home_layout': '首页编排', 'packages': '套餐', 'credits': '积分与卡密',
                'system_settings': '系统配置', 'trends': '热点趋势'}.get(module)
        if noun:
            action = {'POST': '新增或执行', 'PATCH': '修改', 'PUT': '保存',
                      'DELETE': '删除', 'GET': '查看', 'HEAD': '查看'}.get(method, '管理') + noun
    if path == '/api/live/lessons/{lid}/members/{uid}':
        action = '调整发言与共享权限'
    if module == 'operation_logs' and path.endswith('/deletion-preview'):
        category, action = 'read', '查询待删除日志数量'
    if module == 'operation_logs' and path.endswith('/delete'):
        category, action = 'sensitive', '删除操作日志'
    action = action_label(path, method) or action
    return {'module': module, 'category': category, 'action': action,
            'object_ref': ' · '.join(f'{key}={value}' for key, value in params.items()
                                   if str(value).isascii() and str(value).isdigit() and len(str(value)) <= 20),
            'method': method, 'route': path}


class AdminAuditMiddleware:
    """Persist intent before dispatch, then report HTTP outcome without hiding committed changes."""

    def __init__(self, app, routers):
        self.app = app
        # Use the declared routers; FastAPI releases may mount them lazily.
        self.routes = [route for router in routers for route in router.routes if isinstance(route, APIRoute)]

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not scope['path'].startswith('/api/'):
            return await self.app(scope, receive, send)
        route, params = None, {}
        for candidate in self.routes:
            match, child = candidate.matches(scope)
            if match == Match.FULL:
                route, params = candidate, child.get('path_params', {})
                break
        if route is None:
            return await self.app(scope, receive, send)
        peer = scope.get('client')
        source_ip = str(peer[0])[:64] if peer else ''
        meta_token = admin_audit.REQUEST_META.set({'route': route.path, 'source_ip': source_ip})
        try:
            op = operation(route, scope['method'], params, scope.get('query_string', b'').decode('latin-1'))
            if op is None:
                return await self.app(scope, receive, send)
            authorization = dict(scope.get('headers', [])).get(b'authorization', b'').decode('latin-1')
            try:
                actor = await run_in_threadpool(admin_audit.authenticated_actor, authorization)
                if actor is not None:
                    op['source_ip'] = source_ip
                    entry_id = await run_in_threadpool(admin_audit.begin, actor, op)
            except (sqlite3.Error, OSError):
                logger.error('Administrator audit storage unavailable; management request was blocked')
                response = JSONResponse({'detail': '操作日志暂时无法保存，本次操作尚未执行；请检查服务器存储后重试。'},
                                        status_code=503, headers={'Cache-Control': 'no-store'})
                return await response(scope, receive, send)
            if actor is None:
                return await self.app(scope, receive, send)
            admin_audit.REQUEST_META.get()['entry_id'] = entry_id
            started = time.monotonic()
            status, completed = 500, False

            async def complete(*, interrupted=False):
                try:
                    await run_in_threadpool(admin_audit.finish, entry_id, status,
                        (time.monotonic() - started) * 1000, interrupted=interrupted)
                    return True
                except (sqlite3.Error, OSError):
                    logger.error('Administrator audit outcome unconfirmed for record %s', entry_id)
                    return False

            async def audited_send(message):
                nonlocal status, completed
                if message['type'] == 'http.response.start':
                    status = message['status']
                    completed = await complete()
                    if not completed:
                        message = {**message, 'headers': [*message.get('headers', []), (b'x-admin-audit-state', b'pending')]}
                await send(message)
            try:
                await self.app(scope, receive, audited_send)
            except BaseException:
                await complete(interrupted=True)
                raise
            finally:
                if not completed:
                    await complete(interrupted=True)
        finally:
            admin_audit.REQUEST_META.reset(meta_token)
