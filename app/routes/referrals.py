"""Invitation history and administrator-managed package purchases and cash rebate state."""
from app.services.admin_access import require_permission
from decimal import Decimal
import json
import re
import unicodedata
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator
from app.db import connect
from app.services.auth import administrator, current_user, managed_user
from app.services import referrals, rebate_requests, service_packages
from app.services import feishu_permissions

router = APIRouter()


class PackageCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: StrictStr = Field(min_length=1, max_length=100)
    description: StrictStr = Field(default='', max_length=50000)
    price_yuan: Decimal = Field(ge=0, le=100000000, decimal_places=2)
    rebate_percent: Decimal = Field(default=Decimal('5'), ge=0, le=100, decimal_places=2)
    enabled: StrictBool = True
    benefits: dict = Field(default_factory=dict)

    @field_validator('price_yuan', 'rebate_percent', mode='before')
    @classmethod
    def no_boolean_amount(cls, value):
        if isinstance(value, bool):
            raise ValueError('金额和比例必须为数字')
        return value


class PackageUpdate(PackageCreate):
    name: StrictStr | None = Field(default=None, min_length=1, max_length=100)
    description: StrictStr | None = Field(default=None, max_length=50000)
    price_yuan: Decimal | None = Field(default=None, ge=0, le=100000000, decimal_places=2)
    rebate_percent: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    enabled: StrictBool | None = None
    benefits: dict | None = None

    @field_validator('name', 'description', 'price_yuan', 'rebate_percent', 'enabled', 'benefits')
    @classmethod
    def no_null_fields(cls, value):
        if value is None:
            raise ValueError('配置项不能为 null')
        return value


class PurchaseCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    package_id: StrictInt = Field(gt=0)
    feishu_recipient: dict | None = None


class RebateUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    redeemed: StrictBool


class RebateRequestCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    contact_type: str | None = None
    contact: StrictStr | None = Field(default=None, max_length=80)
    wechat_id: StrictStr = Field(default='', max_length=80)
    wechat_mobile: StrictStr = Field(default='', max_length=16)

    @model_validator(mode='before')
    @classmethod
    def accept_legacy_contact(cls, values):
        if isinstance(values, dict):
            values = dict(values)
            if not values.get('wechat_id') and not values.get('wechat_mobile'):
                if values.get('contact_type') == 'wechat':
                    values['wechat_id'] = values.get('contact', '')
                elif values.get('contact_type') == 'phone':
                    values['wechat_mobile'] = values.get('contact', '')
        return values

    @field_validator('wechat_id')
    @classmethod
    def clean_wechat_id(cls, value):
        value = value.strip()
        if any(char.isspace() or unicodedata.category(char).startswith('C') for char in value):
            raise ValueError('微信号不能包含空白或控制字符')
        return value

    @field_validator('wechat_mobile')
    @classmethod
    def clean_wechat_mobile(cls, value):
        value = value.strip()
        if value and not re.fullmatch(r'(?:1\d{10}|\+[1-9]\d{6,14})', value):
            raise ValueError('请输入有效的微信手机号')
        return value

    @model_validator(mode='after')
    def require_contact(self):
        if not self.wechat_id and not self.wechat_mobile:
            raise ValueError('请至少填写微信号或微信手机号')
        if self.contact_type not in (None, 'wechat', 'phone'):
            raise ValueError('联系方式类型无效')
        if self.contact is not None and not self.contact.strip():
            raise ValueError('联系方式不能为空')
        return self

    def legacy_primary(self):
        if self.wechat_id:
            return 'wechat', self.wechat_id
        return 'phone', self.wechat_mobile


def _ordinary_user(db, uid, actor):
    if managed_user(db, uid, actor)['is_admin']:
        raise HTTPException(404, '普通用户不存在')


@router.get('/api/profile/referrals')
def referral_profile(user=Depends(current_user)):
    with connect() as db:
        db.execute('BEGIN')
        return referrals.profile(db, user['id'])


@router.get('/api/profile/referrals/{uid}/package-purchases')
def referred_purchases(uid: int, user=Depends(current_user)):
    with connect() as db:
        if not db.execute('SELECT 1 FROM users WHERE id=? AND referrer_id=? AND is_admin=0', (uid, user['id'])).fetchone():
            raise HTTPException(404, '邀请记录不存在')
        return service_packages.purchases(db, uid)


@router.get('/api/profile/referrals/{uid}/rebate-request')
def rebate_request_preview(uid: int, response: Response, user=Depends(current_user)):
    response.headers['Cache-Control'] = 'no-store'
    with connect() as db:
        db.execute('BEGIN')
        return rebate_requests.preview(db, user['id'], uid)


@router.post('/api/profile/referrals/{uid}/rebate-request', status_code=201)
def create_rebate_request(uid: int, payload: RebateRequestCreate, response: Response,
                          background_tasks: BackgroundTasks, user=Depends(current_user)):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        contact_type, contact = payload.legacy_primary()
        result, created, enqueue = rebate_requests.create(
            db, user['id'], uid, contact_type, contact, payload.wechat_id, payload.wechat_mobile)
    response.headers['Cache-Control'] = 'no-store'
    if enqueue:
        background_tasks.add_task(rebate_requests.process_notification, result['id'])
    if not created:
        response.status_code = 200
    return result


@router.get('/api/admin/service-packages')
def packages(user=Depends(require_permission('packages'))):
    with connect() as db:
        return service_packages.catalog(db)


@router.get('/api/admin/feishu/chats')
def feishu_chats(response: Response, user=Depends(require_permission('packages'))):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return feishu_permissions.list_chats()
    except feishu_permissions.GrantError as error:
        raise HTTPException(503, str(error), headers={'Cache-Control': 'no-store'}) from error


@router.get('/api/admin/rebate-requests')
def admin_rebate_requests(page: int = Query(default=1, ge=1),
                          page_size: int = Query(default=10, ge=1, le=100),
                          mail_status: str = Query(default='', pattern='^(|pending|processing|sent|failed)$'),
                          q: str = Query(default='', max_length=200), user=Depends(require_permission('packages'))):
    with connect() as db:
        return rebate_requests.list_requests(db, user, page=page, page_size=page_size,
                                             mail_status=mail_status, q=q)


@router.delete('/api/admin/rebate-requests/{request_id}', status_code=204)
def delete_admin_rebate_request(request_id: int, user=Depends(require_permission('packages'))):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        rebate_requests.delete_request(db, request_id, user)
    return Response(status_code=204)


@router.post('/api/admin/service-packages', status_code=201)
def create_package(payload: PackageCreate, user=Depends(require_permission('packages'))):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        return service_packages.save_package(db, None, payload.model_dump(), user)


@router.patch('/api/admin/service-packages/{pid}')
def update_package(pid: int, payload: PackageUpdate, user=Depends(require_permission('packages'))):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        return service_packages.save_package(db, pid, payload.model_dump(exclude_unset=True), user)


@router.delete('/api/admin/service-packages/{pid}', status_code=204)
def delete_package(pid: int, user=Depends(require_permission('packages'))):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        service_packages.delete_package(db, pid)
    return Response(status_code=204)


@router.get('/api/admin/users/{uid}/package-purchases')
def user_purchases(uid: int, user=Depends(require_permission('users'))):
    with connect() as db:
        _ordinary_user(db, uid, user)
        return service_packages.purchases(db, uid, include_removals=True)


@router.delete('/api/admin/users/{uid}/package-benefit-removals', status_code=204)
def clear_package_benefit_removals(uid: int, user=Depends(require_permission('users'))):
    """Hide the user's current Feishu cleanup history without cancelling queued work."""
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        _ordinary_user(db, uid, user)
        db.execute('UPDATE package_benefit_removals SET dismissed=1 WHERE user_id=? AND dismissed=0', (uid,))
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})


@router.post('/api/admin/users/{uid}/package-purchases', status_code=201)
def add_purchase(uid: int, payload: PurchaseCreate, background_tasks: BackgroundTasks,
                 user=Depends(require_permission('users'))):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        _ordinary_user(db, uid, user)
        result = service_packages.add_purchase(db, uid, payload.package_id, user['id'],
                                               recipient=payload.feishu_recipient, actor=user)
    background_tasks.add_task(_process_benefit_purchase, result['purchase_id'])
    return service_packages.read_purchase(uid, result['purchase_id'])


def _process_benefit_purchase(purchase_id):
    """Process Feishu permissions after the local purchase transaction commits."""
    from app.services.package_benefits import process_purchase
    process_purchase(purchase_id)


def _process_benefit_removals():
    """Process retried Feishu cleanup jobs after their database transaction commits."""
    from app.services.package_benefits import process_pending_removals
    process_pending_removals()


@router.get('/api/admin/users/{uid}/package-purchases/{purchase_id}/benefits')
def purchase_benefits(uid: int, purchase_id: int, user=Depends(require_permission('users'))):
    with connect() as db:
        _ordinary_user(db, uid, user)
        return service_packages.benefit_details(db, uid, purchase_id)


@router.post('/api/admin/users/{uid}/package-purchases/{purchase_id}/benefits/retry', status_code=202)
def retry_purchase_benefits(uid: int, purchase_id: int, background_tasks: BackgroundTasks,
                            user=Depends(require_permission('users'))):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        _ordinary_user(db, uid, user)
        result = service_packages.benefit_details(db, uid, purchase_id)
        retryable = [grant for grant in result['grants'] if grant['kind'] == 'feishu' and
                     grant['status'] in ('pending', 'failed')]
        retryable_removals = [removal for removal in result['removals'] if removal['status'] == 'failed']
        if not retryable and not retryable_removals:
            raise HTTPException(409, '沒有待處理或失敗的飛書授權')
        for grant in retryable:
            payload = dict(grant['payload'])
            for field in ('invited_user_id', 'invitation_status', 'organization_active', 'chat_status'):
                payload.pop(field, None)
            db.execute('''UPDATE package_benefit_grants SET status='pending',error='',payload=?,lease_until=0,
                updated=strftime('%s','now') WHERE id=? AND status IN ('pending','failed')''',
                (json.dumps(payload, ensure_ascii=False), grant['id']))
        for removal in retryable_removals:
            db.execute('''UPDATE package_benefit_removals SET status='pending',error='',lease_until=0,
                updated=strftime('%s','now') WHERE id=? AND status='failed' ''', (removal['id'],))
    if retryable:
        background_tasks.add_task(_process_benefit_purchase, purchase_id)
    if retryable_removals:
        background_tasks.add_task(_process_benefit_removals)
    return {'accepted': True}


@router.delete('/api/admin/users/{uid}/package-purchases/{purchase_id}', status_code=204)
def remove_purchase(uid: int, purchase_id: int, user=Depends(require_permission('users'))):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        _ordinary_user(db, uid, user)
        service_packages.remove_purchase(db, uid, purchase_id)
    return Response(status_code=204)


@router.patch('/api/admin/users/{uid}/rebate')
def update_rebate(uid: int, payload: RebateUpdate, user=Depends(require_permission('users'))):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        _ordinary_user(db, uid, user)
        if not payload.redeemed:
            raise HTTPException(409, '返利状态只能从待兑换标记为已兑换，不能恢复为待兑换')
        return service_packages.settle(db, uid, payload.redeemed)
