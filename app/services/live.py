"""Course membership and classroom persistence shared by authenticated routes."""
import time
from datetime import date
from fastapi import HTTPException
from app.services.auth import managed_user
from app.services.admin_access import has_permission
from app.services import live_media as media


def manage(course, user):
    """Return whether an administrator can manage a course regardless of its creator."""
    return has_permission(user, 'courses')


def course(db, cid, user):
    row = db.execute('SELECT * FROM live_courses WHERE id=?', (cid,)).fetchone()
    privileged = row and (manage(row, user) or row['host_id'] == user['id'])
    enrolled = row and row['publication_status'] == 'published' and (row['access_mode'] == 'public' or db.execute(
            '''SELECT 1 WHERE EXISTS (SELECT 1 FROM live_members WHERE course_id=? AND user_id=?) OR
            EXISTS (SELECT 1 FROM package_course_grants g WHERE g.course_id=? AND g.user_id=? AND
                EXISTS (SELECT 1 FROM service_package_purchases p WHERE p.benefit_source_id=g.purchase_id
                    AND p.user_id=g.user_id AND p.removed IS NULL) AND
                (access_start_date IS NULL OR (access_start_date<=? AND access_end_date>=?))) OR
            (EXISTS (SELECT 1 FROM course_self_enrollments WHERE course_id=? AND user_id=?) AND
             NOT EXISTS (SELECT 1 FROM course_purchases WHERE course_id=? AND user_id=?)) OR
            EXISTS (SELECT 1 FROM course_purchases WHERE course_id=? AND user_id=? AND
                ((access_start_date IS NOT NULL AND access_start_date<=? AND access_end_date>=?) OR
                 (access_start_date IS NULL AND (access_expires_at IS NULL OR access_expires_at>?))))''',
            (cid, user['id'], cid, user['id'], date.today().isoformat(), date.today().isoformat(),
             cid, user['id'], cid, user['id'], cid, user['id'],
             date.today().isoformat(), date.today().isoformat(), time.time())).fetchone())
    if not row or not (privileged or enrolled):
        raise HTTPException(404, '课程不存在或未加入课程')
    result = dict(row)
    result.pop('points_access_days', None)
    return result


def lesson(db, lid, user, *, host=False, manager=False):
    row = db.execute('SELECT * FROM live_lessons WHERE id=?', (lid,)).fetchone()
    if not row:
        raise HTTPException(404, '课次不存在')
    from app.services.course_learning import can_preview_lesson
    if not host and not manager and can_preview_lesson(db, row['course_lesson_id']):
        parent = dict(db.execute('SELECT * FROM live_courses WHERE id=?', (row['course_id'],)).fetchone())
    else:
        parent = course(db, row['course_id'], user)
    if host and parent['host_id'] != user['id']:
        raise HTTPException(403, '仅课程主持人可以操作')
    if manager and not manage(parent, user):
        raise HTTPException(403, '需要课程管理权限')
    return dict(row), parent


def require_live(row):
    if row['status'] != 'live':
        raise HTTPException(409, '课堂尚未开始或已经结束')


def require_present(db, lid, uid):
    row = db.execute('SELECT * FROM live_presence WHERE lesson_id=? AND user_id=?', (lid, uid)).fetchone()
    if not row or row['seen'] < time.time() - media.settings()['presence_seconds']:
        raise HTTPException(409, '请先加入课堂')
    return dict(row)


def validate_people(db, ids, actor):
    for uid in set(ids):
        if uid == actor['id']:
            continue
        managed_user(db, uid, actor)


def recording_status(db, lid):
    row = db.execute('SELECT status FROM live_recordings WHERE lesson_id=? ORDER BY id DESC LIMIT 1', (lid,)).fetchone()
    return row['status'] if row else 'idle'


def recording_error_message(error):
    """Translate recorder diagnostics into actionable classroom guidance."""
    if error == '用户取消启动录制':
        return ''
    if 'Start signal not received' in error:
        return '录制器未收到音视频启动信号。请先共享屏幕或开启摄像头/麦克风，确认课堂中出现画面或声音后再重试；若仍失败，请联系管理员检查录制服务。'
    if 'websocket url timeout reached' in error.lower():
        return '服务器上的录制浏览器启动超时。请稍后重新开始录制；若再次失败，请联系管理员检查录制服务的 CPU、内存和 Chrome 日志。'
    if '私有视频文件' in error or '共享目录' in error:
        return '录制完成但私有视频文件不可用，请联系管理员检查录制存储。'
    return '录制未能完成。请重试；如果再次失败，请联系管理员检查录制服务。' if error else ''


def lesson_view(db, row, parent, user):
    return {**row, 'course_title': parent['title'], 'is_host': parent['host_id'] == user['id'],
            'can_manage': manage(parent, user), 'configured': media.configured(),
            'materials': [dict(item) for item in db.execute('SELECT id,name,size FROM live_materials WHERE lesson_id=?', (row['id'],))],
            'recordings': [{**dict(item), 'error': recording_error_message(item['error']) if parent['host_id'] == user['id'] or manage(parent, user) else '', 'url': f"/api/live/recordings/{item['id']}/file" if item['status'] == 'ready' else None}
                           for item in db.execute('SELECT id,status,error,quality FROM live_recordings WHERE lesson_id=? ORDER BY id', (row['id'],))],
            'recording_status': recording_status(db, row['id'])}
