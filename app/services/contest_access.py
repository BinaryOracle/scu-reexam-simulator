"""Contest-specific enrollment; legacy open contests retain their access until edited."""
from app.services.admin_access import has_permission
from fastapi import HTTPException


def can_access(db, contest, user):
    return bool(has_permission(user, 'contests') or contest['access_mode'] == 'all' or db.execute(
        '''SELECT 1 WHERE EXISTS (SELECT 1 FROM contest_participants WHERE contest_id=? AND user_id=?)
            OR EXISTS (SELECT 1 FROM contest_service_packages cp
                JOIN service_package_purchases p ON p.package_id=cp.package_id
                WHERE cp.contest_id=? AND p.user_id=? AND p.removed IS NULL)''',
        (contest['id'], user['id'], contest['id'], user['id'])).fetchone())


def require_access(db, cid, user):
    contest = db.execute('SELECT * FROM contests WHERE id=?', (cid,)).fetchone()
    if not contest:
        raise HTTPException(404, '比赛不存在')
    if not can_access(db, contest, user):
        raise HTTPException(403, '你不在本场比赛的参赛名单中，请联系管理员')
    return contest


def set_participants(db, cid, ids):
    """Replace a roster in the caller's transaction; reject stale or administrator IDs."""
    ids = set(ids)
    for uid in ids:
        if not db.execute('SELECT 1 FROM users WHERE id=? AND is_admin=0', (uid,)).fetchone():
            raise HTTPException(422, '参赛名单包含不存在的用户或管理员，请刷新名单后重试')
    db.execute('DELETE FROM contest_participants WHERE contest_id=?', (cid,))
    db.executemany('INSERT INTO contest_participants(contest_id,user_id) VALUES (?,?)', ((cid, uid) for uid in ids))
    db.execute("UPDATE contests SET access_mode='selected' WHERE id=?", (cid,))


def set_packages(db, cid, package_ids):
    """Replace the package services that automatically grant entry to this contest."""
    package_ids = set(package_ids)
    for package_id in package_ids:
        if not db.execute('SELECT 1 FROM service_packages WHERE id=?', (package_id,)).fetchone():
            raise HTTPException(422, '参赛套餐包含不存在的套餐，请刷新后重试')
    db.execute('DELETE FROM contest_service_packages WHERE contest_id=?', (cid,))
    db.executemany('INSERT INTO contest_service_packages(contest_id,package_id) VALUES (?,?)',
                   ((cid, package_id) for package_id in package_ids))
