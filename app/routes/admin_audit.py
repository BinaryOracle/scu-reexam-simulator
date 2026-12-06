"""Read-only administrator history is reserved to the superadministrator."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.db import connect
from app.services import admin_audit
from app.services.admin_access import superadministrator

router = APIRouter(prefix='/api/admin/operation-logs', tags=['操作日志'],
                   dependencies=[Depends(superadministrator)])


@router.get('/filters')
def filters(response: Response):
    response.headers['Cache-Control'] = 'no-store'
    with connect() as db:
        return admin_audit.filters(db)


@router.get('')
def listing(response: Response, actor_id: int | None = Query(default=None, ge=1),
            module: str | None = Query(default=None, max_length=40),
            category: Literal['important', 'all', 'mutation', 'sensitive', 'read', 'authentication'] = 'important',
            outcome: Literal['success', 'failure', 'denied', 'pending'] | None = None,
            start_date: date | None = None, end_date: date | None = None,
            page: int = Query(default=1, ge=1, le=1000000), page_size: int = Query(default=20, ge=1, le=100),
            snapshot_id: int | None = Query(default=None, ge=0, le=2**63-1)):
    if module is not None and module not in admin_audit.MODULE_LABELS:
        raise HTTPException(422, '请选择有效的操作模块')
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, '开始日期不能晚于结束日期')
    if end_date and end_date.year == 9999:
        raise HTTPException(422, '结束日期超出支持范围')
    response.headers['Cache-Control'] = 'no-store'
    with connect() as db:
        db.execute('BEGIN')
        return admin_audit.list_entries(db, actor_id=actor_id, module=module, category=category,
            outcome=outcome, start_date=start_date, end_date=end_date, page=page, page_size=page_size,
            snapshot_id=snapshot_id)


@router.get('/{entry_id}')
def detail(entry_id: int, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    with connect() as db:
        result = admin_audit.entry(db, entry_id)
    if result is None:
        raise HTTPException(404, '操作记录不存在')
    return result
