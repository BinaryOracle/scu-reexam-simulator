"""Superadministrator-only management of administrator identities and module grants."""
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from app.db import allocate_user_id, connect
from app.services.admin_access import MODULES, PERMISSION_IDS
from app.services.auth import current_user, public_user
from app.services.account_deletion import delete_account, remove_account_files
from app.services.password_vault import decrypt_password, encrypt_password
from app.services.security import hash_password


def owner(actor=Depends(current_user)):
    """Keep administrator identity management exclusive to the active superadministrator."""
    if not actor['is_admin'] or not actor['is_superadmin']:
        raise HTTPException(403, '仅超级管理员可以管理管理员账号与权限')
    return actor


router = APIRouter(prefix='/api/admin/administrators', tags=['管理员管理'], dependencies=[Depends(owner)])


class AdministratorFields(BaseModel):
    model_config = ConfigDict(extra='forbid')

    @field_validator('username', check_fields=False)
    @classmethod
    def username_value(cls, value):
        if not value.strip() or any(ord(char) < 32 for char in value):
            raise ValueError('请输入有效的用户名')
        return value

    @field_validator('email', check_fields=False)
    @classmethod
    def email_value(cls, value):
        if value is None or not value.strip():
            return None
        from app.services.email_auth import normalize_email
        return normalize_email(value)

    @field_validator('admin_permissions', check_fields=False)
    @classmethod
    def permission_values(cls, value):
        if len(set(value)) != len(value) or set(value) - set(PERMISSION_IDS):
            raise ValueError('请选择有效且不重复的后台模块')
        return value


class AdministratorCreate(AdministratorFields):
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=4096)
    email: str | None = None
    is_active: StrictBool = True
    admin_permissions: list[str] = Field(default_factory=list, max_length=len(PERMISSION_IDS))


class AdministratorUpdate(AdministratorFields):
    username: str | None = Field(default=None, min_length=1, max_length=200)
    email: str | None = None
    is_active: StrictBool | None = None
    admin_permissions: list[str] | None = Field(default=None, max_length=len(PERMISSION_IDS))

    @field_validator('username', 'is_active', 'admin_permissions', mode='before')
    @classmethod
    def supplied_value(cls, value):
        if value is None:
            raise ValueError('请提供有效的管理员信息')
        return value


class PasswordUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    password: str = Field(min_length=1, max_length=4096)


def find_administrator(db, uid):
    row = db.execute('SELECT * FROM users WHERE id=? AND is_admin=1', (uid,)).fetchone()
    if row is None:
        raise HTTPException(404, '管理员账号不存在')
    return row


def account_view(db, row):
    return {**public_user(row, db=db), 'password_available': bool(row['password_ciphertext'])}


def replace_permissions(db, uid, permissions):
    db.execute('DELETE FROM admin_permissions WHERE user_id=?', (uid,))
    db.executemany('INSERT INTO admin_permissions(user_id,permission) VALUES (?,?)',
                   ((uid, permission) for permission in permissions))


@router.get('/modules')
def modules():
    return MODULES


@router.get('')
def administrators():
    with connect() as db:
        return [account_view(db, row) for row in db.execute('SELECT * FROM users WHERE is_admin=1 ORDER BY is_superadmin DESC,id DESC')]


@router.post('', status_code=201)
def create_administrator(payload: AdministratorCreate):
    from app.services import referrals
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            uid = allocate_user_id(db)
            db.execute('''INSERT INTO users(id,username,password,password_ciphertext,email,is_admin,is_active,
                interview_credits,can_interview,can_exam,can_practice,can_training,can_coding,invite_code)
                VALUES (?,?,?,?,?,1,?,999999,1,1,1,1,1,?)''',
                (uid, payload.username, hash_password(payload.password), encrypt_password(payload.password),
                 payload.email, payload.is_active, referrals._code(db)))
            replace_permissions(db, uid, payload.admin_permissions)
        except sqlite3.IntegrityError as error:
            raise HTTPException(409, '用户名或邮箱已存在，请使用其他用户名或邮箱') from error
        return account_view(db, find_administrator(db, uid))


@router.patch('/{uid}')
def update_administrator(uid: int, payload: AdministratorUpdate):
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, '请提供需要修改的管理员信息')
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        account = find_administrator(db, uid)
        if account['is_superadmin'] and ('admin_permissions' in changes or changes.get('is_active') is False):
            raise HTTPException(409, '超级管理员始终拥有全部权限，不能停用或修改其权限')
        permissions = changes.pop('admin_permissions', None)
        try:
            if changes:
                assignments = ','.join(f'{key}=?' for key in changes)
                db.execute(f'UPDATE users SET {assignments} WHERE id=?', (*changes.values(), uid))
            if permissions is not None:
                replace_permissions(db, uid, permissions)
            if 'email' in changes:
                for mailbox in (account['email'], changes['email']):
                    db.execute('DELETE FROM email_challenges WHERE email=? COLLATE NOCASE', (mailbox,))
                db.execute('DELETE FROM account_email_challenges WHERE user_id=?', (uid,))
            if changes.get('is_active') is False:
                db.execute('DELETE FROM sessions WHERE user_id=?', (uid,))
        except sqlite3.IntegrityError as error:
            raise HTTPException(409, '用户名或邮箱已存在，请使用其他用户名或邮箱') from error
        from app.services.admin_audit import describe_changed_fields
        describe_changed_fields(db, payload.model_fields_set, {
            'username': '登录名', 'email': '邮箱', 'is_active': '账号启用状态',
            'admin_permissions': '后台模块访问权限',
        }, action='修改管理员账号')
        return account_view(db, find_administrator(db, uid))


@router.post('/{uid}/password')
def reset_password(uid: int, payload: PasswordUpdate):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        find_administrator(db, uid)
        db.execute('UPDATE users SET password=?,password_ciphertext=? WHERE id=?',
                   (hash_password(payload.password), encrypt_password(payload.password), uid))
        db.execute('DELETE FROM sessions WHERE user_id=?', (uid,))
    return {'message': '密码已重置，该管理员需要重新登录'}


@router.post('/{uid}/reveal-password')
def reveal_password(uid: int):
    with connect() as db:
        account = find_administrator(db, uid)
        if not account['password_ciphertext']:
            raise HTTPException(409, '旧账号密码不可恢复，请重置密码或由管理员成功登录一次后再查看')
        password = decrypt_password(account['password_ciphertext'])
    return JSONResponse({'password': password}, headers={'Cache-Control': 'no-store'})


@router.delete('/{uid}', status_code=204)
def delete_administrator(uid: int, actor=Depends(owner)):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        account = find_administrator(db, uid)
        if account['is_superadmin'] or uid == actor['id']:
            raise HTTPException(409, '不能删除超级管理员或当前登录账号')
        files = delete_account(db, account)
    remove_account_files(files)
