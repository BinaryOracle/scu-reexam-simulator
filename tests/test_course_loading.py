from test_system import client, login
from test_course_learning import create_ready_course


def test_course_video_playback_uses_ticket_lifetime_private_cache_and_byte_ranges(client):
    import time
    from app.db import connect
    from app.routes.courses import asset_path
    admin = login(client, 'manager')
    course = create_ready_course(client, admin, '流式播放课程')
    lesson = course['sections'][0]['lessons'][0]
    uploaded = client.post(f"/api/courses/lessons/{lesson['id']}/assets?kind=video", headers=admin,
                           files={'file': ('stream.mp4', b'course-video-stream-data', 'video/mp4')})
    assert uploaded.status_code == 201, uploaded.text
    with connect() as db:
        asset = dict(db.execute('SELECT * FROM course_assets WHERE id=?', (uploaded.json()['id'],)).fetchone())
    path = asset_path(asset['storage_name'])
    path.write_bytes(b'course-video-stream-data')
    ticket = client.post(f"/api/courses/assets/{asset['id']}/playback", headers=admin)
    assert ticket.status_code == 200, ticket.text
    response = client.get(ticket.json()['url'], headers={'Range': 'bytes=7-12'})
    assert response.status_code == 206
    assert response.content == b'video-'
    assert response.headers['accept-ranges'] == 'bytes'
    cache = response.headers['cache-control']
    assert cache.startswith('private, max-age=') and cache.endswith(', no-transform')
    max_age = int(cache.split('max-age=')[1].split(',')[0])
    assert 0 < max_age <= ticket.json()['expires'] - time.time() + 1
    assert response.headers['x-accel-buffering'] == 'no'


def test_reading_outline_omits_all_other_lesson_assets_and_private_descriptions(client):
    from app.db import connect
    admin, alice = login(client, 'manager'), login(client, 'alice')
    course = create_ready_course(client, admin, '大量课程内容', access_mode='roster')
    cid, section = course['id'], course['sections'][0]
    with connect() as db:
        db.execute('UPDATE course_sections SET preview_enabled=1 WHERE id=?', (section['id'],))
        for index in range(80):
            db.execute('INSERT INTO course_lessons(course_id,section_id,title,description,position) VALUES (?,?,?,?,?)',
                       (cid, section['id'], f'课时{index}', '私有课时正文' * 100, index + 1))
    response = client.get(f'/api/courses/{cid}/outline', headers=alice)
    assert response.status_code == 200, response.text
    outline = response.json()
    assert outline['title'] == course['title'] and not outline['can_manage']
    assert outline['progress_summary']['total'] == 81
    assert len(outline['sections'][0]['lessons']) == 81
    assert all(not row['locked'] for row in outline['sections'][0]['lessons'])
    assert all('items' not in row and 'description' not in row
               for row in outline['sections'][0]['lessons'])
    assert 'enrollment_summary' not in outline
    assert len(response.content) < 25000
    with connect() as db:
        db.execute('UPDATE course_sections SET preview_enabled=0 WHERE id=?', (section['id'],))
    assert all(row['locked'] for row in client.get(f'/api/courses/{cid}/outline', headers=alice).json()['sections'][0]['lessons'])
    with connect() as db:
        db.execute("UPDATE live_courses SET publication_status='draft' WHERE id=?", (cid,))
    assert client.get(f'/api/courses/{cid}/outline', headers=alice).status_code == 404
    assert client.get(f'/api/courses/{cid}/outline', headers=admin).status_code == 200


def test_lesson_metadata_uses_fixed_queries_for_many_assets(client):
    from app.db import connect
    from app.services import course_learning
    admin = login(client, 'manager')
    course = create_ready_course(client, admin, '资料数量查询')
    lesson = course['sections'][0]['lessons'][0]
    with connect() as db:
        asset = db.execute('SELECT id FROM course_assets WHERE lesson_id=?', (lesson['id'],)).fetchone()[0]
        for index in range(60):
            db.execute("INSERT INTO course_lesson_items(lesson_id,kind,asset_id,position) VALUES (?,'document',?,?)",
                       (lesson['id'], asset, index + 1))
        user = dict(db.execute("SELECT * FROM users WHERE username='manager'").fetchone())
        row = dict(db.execute('SELECT * FROM course_lessons WHERE id=?', (lesson['id'],)).fetchone())
        statements = []
        db.set_trace_callback(statements.append)
        result = course_learning.lesson_view(db, row, user)
        db.set_trace_callback(None)
    assert len(result['items']) == 61
    assert all(item['asset']['id'] == asset for item in result['items'])
    assert len([statement for statement in statements if statement.startswith('SELECT')]) <= 4


def test_course_directory_excludes_lesson_files_and_uses_batch_queries(client):
    from app.db import connect
    from app.services import course_learning
    admin = login(client, 'manager')
    course = create_ready_course(client, admin, '轻量课程目录')
    section = course['sections'][0]
    with connect() as db:
        for index in range(40):
            db.execute('INSERT INTO course_lessons(course_id,section_id,title,description,position) VALUES (?,?,?,?,?)',
                       (course['id'], section['id'], f'资料课时{index}', '课程目录中的说明' * 200, index + 1))
    response = client.get(f"/api/courses/{course['id']}?include_content=false", headers=admin)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['progress_summary']['total'] == 41
    lessons = result['sections'][0]['lessons']
    assert len(lessons) == 41
    assert all('items' not in row and 'description_html' not in row and 'description' not in row for row in lessons)
    assert lessons[1]['description_summary'].startswith('课程目录中的说明')
    assert 'enrollment_summary' not in result
    assert len(response.content) < 45000
    with connect() as db:
        user = dict(db.execute("SELECT * FROM users WHERE username='manager'").fetchone())
        statements = []
        db.set_trace_callback(statements.append)
        course_learning.course_detail(db, course['id'], user, include_content=False)
        db.set_trace_callback(None)
    assert len([statement for statement in statements if statement.startswith('SELECT')]) < 15
    assert not any('FROM course_assets' in statement or 'FROM course_lesson_items' in statement
                   for statement in statements)


def test_public_directory_batches_subject_metadata_queries(client):
    from app.db import connect
    from app.services import course_learning
    admin = login(client, 'manager')
    course = create_ready_course(client, admin, '课程广场大目录')
    with connect() as db:
        for index in range(50):
            db.execute('INSERT INTO course_lessons(course_id,section_id,title,position) VALUES (?,?,?,?)',
                       (course['id'], course['sections'][0]['id'], f'课时{index}', index + 1))
        user = dict(db.execute("SELECT * FROM users WHERE username='manager'").fetchone())
        statements = []
        db.set_trace_callback(statements.append)
        result = course_learning.public_preview(db, course['id'], user)
        db.set_trace_callback(None)
    assert result['lesson_count'] == 51
    assert result['sections'][0]['lessons'][0]['content_kinds'] == ['document']
    assert len([statement for statement in statements if statement.startswith('SELECT')]) < 10
