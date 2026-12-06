"""Administrator history and confirmed cleanup are reserved to the superadministrator."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from app.db import connect
from app.services import admin_audit
from app.services.admin_access import superadministrator

router = APIRouter(prefix='/api/admin/operation-logs', tags=['操作日志'],
                   dependencies=[Depends(superadministrator)])


class DeletionSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['selected', 'time']
    entry_ids: list[StrictInt] = Field(default_factory=list, max_length=500)
    start_date: date | None = None
    end_date: date | None = None
    snapshot_id: int | None = Field(default=None, ge=0, le=2**63-1)

    @model_validator(mode='after')
    def valid_selection(self):
        if self.mode == 'selected':
            if (not self.entry_ids or len(set(self.entry_ids)) != len(self.entry_ids)
                or any(value < 1 or value > 2**63-1 for value in self.entry_ids)
                or self.start_date is not None or self.end_date is not None):
                raise ValueError('请选择 1 至 500 条不同的有效日志，不可同时指定日期')
        elif (self.entry_ids or not self.start_date or not self.end_date
              or self.start_date > self.end_date or self.end_date.year == 9999):
            raise ValueError('按时间删除必须提供有效的完整日期范围，不可同时指定日志编号')
        return self


class ConfirmedDeletion(DeletionSelection):
    snapshot_id: int = Field(ge=0, le=2**63-1)
    expected_count: int = Field(ge=1)


@router.post('/deletion-preview')
def deletion_preview(body: DeletionSelection, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    with connect() as db:
        db.execute('BEGIN')
        return admin_audit.deletion_preview(db, body)


@router.post('/delete')
def delete_entries(body: ConfirmedDeletion, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        return admin_audit.delete_entries(db, body)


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
