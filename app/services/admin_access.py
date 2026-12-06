"""Administrator module catalog and current-request authorization."""
from fastapi import Depends, HTTPException

MODULES = (
    {'id': 'users', 'label': '用户管理', 'group': '用户与运营', 'view': 'users'},
    {'id': 'courses', 'label': '课程', 'group': '内容与教学', 'view': 'live'},
    {'id': 'packages', 'label': '套餐管理', 'group': '用户与运营', 'view': 'servicePackages'},
    {'id': 'training', 'label': '训练题库', 'group': '内容与教学', 'view': 'trainingAdmin'},
    {'id': 'coding', 'label': '带刷题库', 'group': '内容与教学', 'view': 'codingAdmin'},
    {'id': 'interview_bank', 'label': '面试题库', 'group': '内容与教学', 'view': 'questionBank'},
    {'id': 'interviews', 'label': '面试记录', 'group': '内容与教学', 'view': 'interview'},
    {'id': 'contests', 'label': '上机考试', 'group': '内容与教学', 'view': 'contest'},
    {'id': 'announcements', 'label': '公告管理', 'group': '内容与教学', 'view': 'announcementsAdmin'},
    {'id': 'home_layout', 'label': '首页编排', 'group': '内容与教学', 'view': 'homeLayoutAdmin'},
    {'id': 'credits', 'label': '积分与卡密', 'group': '用户与运营', 'view': 'vouchers'},
    {'id': 'trends', 'label': '热点趋势', 'group': '内容与教学', 'view': 'trends'},
    {'id': 'system_settings', 'label': '系统设置', 'group': '平台配置', 'view': 'systemSettings'},
)
PERMISSION_IDS = tuple(module['id'] for module in MODULES)


def effective_permissions(db, user):
    """Return known grants in catalog order; root always has every module."""
    if not user['is_admin']:
        return []
    if user['is_superadmin']:
        return list(PERMISSION_IDS)
    granted = {row[0] for row in db.execute('SELECT permission FROM admin_permissions WHERE user_id=?', (user['id'],))}
    return [permission for permission in PERMISSION_IDS if permission in granted]


def has_permission(user, permission):
    """Check effective grants carried by the freshly authenticated account."""
    return bool(user['is_admin'] and (user.get('is_superadmin') or permission in user.get('admin_permissions', [])))


def require_permission(permission):
    """Build a module dependency without changing ordinary learning access."""
    if permission not in PERMISSION_IDS:
        raise ValueError('Unknown administrator permission')
    from app.services.auth import current_user
    def authorized(user=Depends(current_user)):
        if not has_permission(user, permission):
            raise HTTPException(403, '没有此后台模块的管理权限')
        return user
    authorized.audit_modules = (permission,)
    return authorized


from app.services.auth import current_user


def superadministrator(user=Depends(current_user)):
    """Require the stable superadministrator identity."""
    if not user or not user['is_superadmin']:
        raise HTTPException(403, '需要超级管理员权限')
    return user



def require_any_permission(*permissions):
    """Authorize shared question-provider selectors for either owning module."""
    if not permissions or any(permission not in PERMISSION_IDS for permission in permissions):
        raise ValueError('Unknown administrator permission')
    def authorized(user=Depends(current_user)):
        if not any(has_permission(user, permission) for permission in permissions):
            raise HTTPException(403, '没有此后台模块的管理权限')
        return user
    authorized.audit_modules = permissions
    return authorized
