"""Authenticated package discovery, purchase enquiries, and administrator follow-up."""
import re
from typing import Literal
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response
from pydantic import Field, StrictInt, StrictStr, field_validator
from app.contact_details import ContactDetails
from app.db import connect
from app.services.auth import current_user, administrator
from app.services import package_interests

router = APIRouter(tags=['套餐购买意向'])


class InterestCreate(ContactDetails):
    package_id: StrictInt = Field(gt=0)
    feishu_mobile: StrictStr = Field(min_length=1, max_length=16)

    @field_validator('feishu_mobile')
    @classmethod
    def validate_feishu_mobile(cls, value):
        value = value.strip()
        if not re.fullmatch(r'(?:1\d{10}|\+[1-9]\d{6,14})', value):
            raise ValueError('请输入 11 位手机号或含国际区号的飞书手机号')
        return value


@router.get('/api/service-packages')
def catalog(response: Response, user=Depends(current_user)):
    response.headers['Cache-Control'] = 'no-store'
    with connect() as db:
        return package_interests.public_catalog(db, user['id'])


@router.post('/api/package-interests', status_code=201)
def create(payload: InterestCreate, response: Response, background_tasks: BackgroundTasks, user=Depends(current_user)):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        result, created, notify_admin = package_interests.create(db, user['id'], payload.package_id,
            payload.contact_type, payload.contact, payload.feishu_mobile)
    response.headers['Cache-Control'] = 'no-store'
    if notify_admin:
        background_tasks.add_task(package_interests.process_notification, result['id'])
    if not created:
        response.status_code = 200
    return result


@router.get('/api/admin/package-interests')
def interests(response: Response, page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=50),
              package_id: int | None = Query(None, gt=0),
              mail_status: Literal['', 'pending', 'processing', 'sent', 'failed'] = '',
              q: str = Query('', max_length=100), user=Depends(administrator)):
    response.headers['Cache-Control'] = 'no-store'
    with connect() as db:
        db.execute('BEGIN')
        return package_interests.list_interests(db, user, page=page, page_size=page_size,
            package_id=package_id, mail_status=mail_status, q=q.strip())


@router.post('/api/admin/package-interests/{iid}/retry-email', status_code=202)
def retry(iid: int, background_tasks: BackgroundTasks, user=Depends(administrator)):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        package_interests.queue_retry(db, iid, user)
    background_tasks.add_task(package_interests.process_notification, iid)
    return {'accepted': True}


@router.delete('/api/admin/package-interests/{iid}', status_code=204)
def delete_interest(iid: int, user=Depends(administrator)):
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        package_interests.delete_interest(db, iid, user)
    return Response(status_code=204)
