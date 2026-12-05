"""Management rosters identify automatic grants independently of manual membership."""
from datetime import date, timedelta

from test_system import client
from test_service_packages import setup_accounts, create_package
from test_course_learning import create_ready_course


def test_course_roster_identifies_active_package_members_with_manual_access(client):
    from app.db import connect

    manager, _, bob, uid = setup_accounts(client)
    course = create_ready_course(client, manager, '双重授权', access_mode='roster', member_ids=[uid])
    package = create_package(client, manager, benefits={'course_ids': [course['id']]})
    path = f'/api/admin/users/{uid}/package-purchases'
    purchase = client.post(path, headers=manager, json={'package_id': package['id']})
    assert purchase.status_code == 201, purchase.text
    course_path = f"/api/courses/{course['id']}"
    detail = client.get(course_path, headers=manager).json()
    assert detail['package_member_ids'] == [uid]
    assert detail['member_ids'] == course['member_ids']
    assert len(detail['enrollment_summary']['students']) == 1
    assert 'package_member_ids' not in client.get(course_path, headers=bob).json()

    with connect() as db:
        db.execute('UPDATE package_course_grants SET access_start_date=?,access_end_date=? WHERE user_id=?',
                   ((date.today() - timedelta(days=2)).isoformat(),
                    (date.today() - timedelta(days=1)).isoformat(), uid))
    assert client.get(course_path, headers=manager).json()['package_member_ids'] == []
    with connect() as db:
        db.execute('UPDATE package_course_grants SET access_end_date=? WHERE user_id=?',
                   ((date.today() + timedelta(days=1)).isoformat(), uid))
    assert client.get(course_path, headers=manager).json()['package_member_ids'] == [uid]

    purchase_id = purchase.json()['items'][0]['id']
    assert client.delete(f'{path}/{purchase_id}', headers=manager).status_code == 204
    detail = client.get(course_path, headers=manager).json()
    assert detail['package_member_ids'] == []
    assert detail['member_ids'] == course['member_ids']
    assert client.get(course_path, headers=bob).status_code == 200
