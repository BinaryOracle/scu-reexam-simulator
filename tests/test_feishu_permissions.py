"""Official Feishu grant protocol, token reuse, and actionable failures."""
import httpx
import pytest


def test_application_token_is_cached_and_grant_uses_permission_api(monkeypatch):
    from app.services import feishu_permissions as feishu
    monkeypatch.setenv('FEISHU_APP_ID', 'cli_test')
    monkeypatch.setenv('FEISHU_APP_SECRET', 'secret-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {'app_id': 'cli_test', 'app_secret': 'secret-test'})
    monkeypatch.delenv('FEISHU_USER_ACCESS_TOKEN', raising=False)
    feishu.clear_token_cache()
    calls = []

    def handler(request):
        import json
        calls.append(request)
        if request.url.path == '/open-apis/auth/v3/tenant_access_token/internal':
            assert json.loads(request.content) == {'app_id': 'cli_test', 'app_secret': 'secret-test'}
            return httpx.Response(200, json={'code': 0, 'tenant_access_token': 'tenant-test', 'expire': 7200})
        assert request.url.path == '/open-apis/drive/v1/permissions/Folder123/members'
        assert request.url.params['type'] == 'folder'
        assert request.headers['Authorization'] == 'Bearer tenant-test'
        assert json.loads(request.content) == {'member_type': 'email', 'member_id': 'student@example.com', 'perm': 'full_access', 'type': 'user'}
        return httpx.Response(200, json={'code': 0, 'data': {'member': {'perm': 'full_access'}}})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    for _ in range(2):
        feishu.grant({'url': 'https://my.feishu.cn/drive/folder/Folder123', 'permission': 'full_access'},
                     {'member_type': 'email', 'member_id': 'student@example.com'})
    assert len(calls) == 3
    feishu.clear_token_cache()


def test_application_token_cache_is_bound_to_the_configured_app(monkeypatch):
    from app.services import feishu_permissions as feishu
    monkeypatch.delenv('FEISHU_USER_ACCESS_TOKEN', raising=False)
    configured = {'app_id': 'cli-first', 'app_secret': 'secret-first'}
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: configured.copy())
    requests = []

    def handler(request):
        import json
        body = json.loads(request.content)
        requests.append(body['app_id'])
        return httpx.Response(200, json={
            'code': 0, 'tenant_access_token': f"token-{body['app_id']}", 'expire': 7200,
        })

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    feishu.clear_token_cache()
    try:
        assert feishu._application_token() == 'token-cli-first'
        configured.update(app_id='cli-second', app_secret='secret-second')
        assert feishu._application_token() == 'token-cli-second'
        assert requests == ['cli-first', 'cli-second']
    finally:
        feishu.clear_token_cache()


def test_group_list_returns_chat_names_across_pages(monkeypatch):
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.params.get('page_token') == 'next':
            return httpx.Response(200, json={'code': 0, 'data': {
                'items': [{'chat_id': 'oc_second', 'name': '答疑群'}], 'has_more': False,
            }})
        return httpx.Response(200, json={'code': 0, 'data': {
            'items': [{'chat_id': 'oc_first', 'name': '课程群'}], 'has_more': True, 'page_token': 'next',
        }})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    assert feishu.list_chats() == [
        {'chat_id': 'oc_first', 'name': '课程群'}, {'chat_id': 'oc_second', 'name': '答疑群'},
    ]
    assert len(calls) == 2
    assert all(call.headers['Authorization'] == 'Bearer tenant-test' for call in calls)


def test_add_chat_member_uses_admin_identity_and_open_id(monkeypatch):
    import json
    from app.services import feishu_oauth, feishu_permissions as feishu
    monkeypatch.setattr(feishu_oauth, 'access_token', lambda: 'admin-token')
    monkeypatch.setattr(feishu, '_application_token', lambda: pytest.fail('user token should be used'))
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={'code': 0})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    feishu.add_chat_member('oc_classroom', 'ou_student')
    assert len(calls) == 1
    assert calls[0].method == 'POST'
    assert calls[0].url.path == '/open-apis/im/v1/chats/oc_classroom/members'
    assert calls[0].url.params['member_id_type'] == 'open_id'
    assert calls[0].headers['Authorization'] == 'Bearer admin-token'
    assert json.loads(calls[0].content) == {'id_list': ['ou_student']}


def test_package_removal_uses_admin_identity_for_group_and_application_identity_for_tenant(monkeypatch):
    import json
    from app.services import feishu_oauth, feishu_permissions as feishu
    monkeypatch.setattr(feishu_oauth, 'access_token', lambda: 'admin-token')
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-token')
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == 'GET':
            return httpx.Response(200, json={'code': 0, 'data': {
                'items': [{'member_id': 'ou_student'}], 'has_more': False,
            }})
        return httpx.Response(200, json={'code': 0, 'data': {}})

    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(handler)))
    feishu.remove_chat_member('oc_classroom', 'ou_student')
    feishu.remove_tenant_user('ou_student')
    assert [(call.method, call.url.path) for call in calls] == [
        ('GET', '/open-apis/im/v1/chats/oc_classroom/members'),
        ('DELETE', '/open-apis/im/v1/chats/oc_classroom/members'),
        ('DELETE', '/open-apis/contact/v3/users/ou_student'),
    ]
    assert calls[0].headers['Authorization'] == 'Bearer tenant-token'
    assert calls[1].headers['Authorization'] == 'Bearer admin-token'
    assert calls[1].url.params['member_id_type'] == 'open_id'
    assert json.loads(calls[1].content) == {'id_list': ['ou_student']}
    assert calls[2].headers['Authorization'] == 'Bearer tenant-token'
    assert calls[2].url.params['user_id_type'] == 'open_id'


def test_package_removal_skips_delete_when_target_is_already_absent(monkeypatch):
    from app.services import feishu_oauth, feishu_permissions as feishu
    monkeypatch.setattr(feishu_oauth, 'access_token', lambda: 'admin-token')
    monkeypatch.setattr(feishu, 'is_chat_member', lambda chat, user: False)
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(
        lambda request: pytest.fail('must not issue a delete for an absent member'))))

    feishu.remove_chat_member('oc_classroom', 'ou_student')


def test_package_removal_verifies_absence_after_feishu_232027(monkeypatch):
    from app.services import feishu_oauth, feishu_permissions as feishu
    membership = iter((True, False))
    monkeypatch.setattr(feishu_oauth, 'access_token', lambda: 'admin-token')
    monkeypatch.setattr(feishu, 'is_chat_member', lambda chat, user: next(membership))
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(
        lambda request: httpx.Response(400, json={'code': 232027}))))

    feishu.remove_chat_member('oc_classroom', 'ou_student')


def test_package_removal_keeps_232027_failure_when_target_is_still_member(monkeypatch):
    from app.services import feishu_oauth, feishu_permissions as feishu
    monkeypatch.setattr(feishu_oauth, 'access_token', lambda: 'admin-token')
    monkeypatch.setattr(feishu, 'is_chat_member', lambda chat, user: True)
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(
        lambda request: httpx.Response(400, json={'code': 232027}))))

    with pytest.raises(feishu.GrantError, match='232027'):
        feishu.remove_chat_member('oc_classroom', 'ou_student')


def test_add_chat_member_requires_admin_identity_when_none_is_connected(monkeypatch):
    from app.services import feishu_oauth, feishu_permissions as feishu
    monkeypatch.setattr(feishu_oauth, 'access_token', lambda: None)
    monkeypatch.setattr(feishu, '_application_token', lambda: pytest.fail('group addition must not use app identity'))
    with pytest.raises(feishu.GrantError, match='尚未连接飞书管理员账号'):
        feishu.add_chat_member('oc_classroom', 'ou_student')


def test_add_chat_member_does_not_hide_stale_admin_authorization(monkeypatch):
    from app.services import feishu_oauth, feishu_permissions as feishu
    monkeypatch.setattr(feishu_oauth, 'access_token', lambda: (_ for _ in ()).throw(feishu_oauth.OAuthError('需重新连接')))
    monkeypatch.setattr(feishu, '_application_token', lambda: pytest.fail('must not bypass a stale admin token'))
    with pytest.raises(feishu.GrantError, match='重新连接'):
        feishu.add_chat_member('oc_classroom', 'ou_student')


def test_member_invitation_refreshes_token_once_after_40004(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    monkeypatch.delenv('FEISHU_USER_ACCESS_TOKEN', raising=False)
    token_requests = []
    invitation_requests = []

    def handler(request):
        if request.url.path == '/open-apis/auth/v3/tenant_access_token/internal':
            app_id = json.loads(request.content)['app_id']
            token_requests.append(app_id)
            value = f'tenant-{len(token_requests)}'
            return httpx.Response(200, json={'code': 0, 'tenant_access_token': value, 'expire': 7200})
        invitation_requests.append(request)
        if len(invitation_requests) == 1:
            return httpx.Response(400, json={'code': 40004, 'msg': 'department unauthorized'})
        return httpx.Response(200, json={'code': 0, 'data': {'user': {'user_id': 'ou_student'}}})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    feishu.clear_token_cache()
    try:
        assert feishu._create_member('18724061548', '学员', None, {
            'department_id': 'od_students', 'employee_type': 5,
        }) == 'ou_student'
        assert token_requests == ['cli-test', 'cli-test']
        assert [request.headers['Authorization'] for request in invitation_requests] == [
            'Bearer tenant-1', 'Bearer tenant-2',
        ]
        assert invitation_requests[0].url.params['client_token'] == invitation_requests[1].url.params['client_token']
        assert json.loads(invitation_requests[0].content) == json.loads(invitation_requests[1].content)
    finally:
        feishu.clear_token_cache()


def test_member_invitation_does_not_retry_40004_more_than_once(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    monkeypatch.delenv('FEISHU_USER_ACCESS_TOKEN', raising=False)
    requests = []
    token_requests = []

    def handler(request):
        if request.url.path == '/open-apis/auth/v3/tenant_access_token/internal':
            token_requests.append(request)
            return httpx.Response(200, json={
                'code': 0, 'tenant_access_token': f'tenant-{len(token_requests)}',
                'expire': 7200,
            })
        requests.append(request)
        return httpx.Response(400, json={'code': 40004, 'msg': 'department unauthorized'})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    feishu.clear_token_cache()
    try:
        with pytest.raises(feishu.GrantError, match='刷新应用令牌并重试一次'):
            feishu._create_member('18724061548', '学员', None, {
                'department_id': 'od_students', 'employee_type': 5,
            })
        assert len(requests) == 2
        assert len(token_requests) == 2
    finally:
        feishu.clear_token_cache()


def test_invitation_without_response_user_id_resolves_pending_member_by_mobile(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    monkeypatch.setattr(feishu.feishu_settings, 'onboarding', lambda: {
        'enabled': True, 'department_id': 'od_students', 'employee_type': 5,
    })
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == '/open-apis/contact/v3/users/batch_get_id':
            lookup_count = calls.count(request.url.path)
            if lookup_count == 1:
                return httpx.Response(200, json={'code': 0, 'data': {'user_list': []}})
            assert json.loads(request.content) == {'mobiles': ['18724061548']}
            return httpx.Response(200, json={'code': 0, 'data': {'user_list': [
                {'mobile': '18724061548', 'user_id': 'ou_student'},
            ]}})
        if request.url.path == '/open-apis/contact/v3/users':
            return httpx.Response(200, json={'code': 0, 'data': {'user': {}}})
        assert request.url.path == '/open-apis/contact/v3/users/ou_student'
        return httpx.Response(200, json={'code': 0, 'data': {
            'user': {'status': {'is_activated': False}},
        }})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    with pytest.raises(feishu.PendingAcceptance) as error:
        feishu.grant({'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'},
                     {'member_type': 'mobile', 'member_id': '18724061548'})
    assert error.value.user_id == 'ou_student'
    assert calls == [
        '/open-apis/contact/v3/users/batch_get_id',
        '/open-apis/contact/v3/users',
        '/open-apis/contact/v3/users/batch_get_id',
        '/open-apis/contact/v3/users/ou_student',
    ]


def test_invitation_without_response_user_id_is_transient_until_mobile_lookup_succeeds(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == '/open-apis/contact/v3/users/batch_get_id':
            return httpx.Response(200, json={'code': 0, 'data': {'user_list': []}})
        assert request.url.path == '/open-apis/contact/v3/users'
        return httpx.Response(200, json={'code': 0, 'data': {'user': {}}})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    with pytest.raises(feishu.TransientGrantError, match='安全重试'):
        feishu._create_member('18724061548', '学员', None, {
            'department_id': 'od_students', 'employee_type': 5,
        })
    assert calls == [
        '/open-apis/contact/v3/users',
        '/open-apis/contact/v3/users/batch_get_id',
    ]


def test_mobile_uses_organization_group_access_without_document_grant(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.delenv('FEISHU_USER_ACCESS_TOKEN', raising=False)
    calls = []
    def handler(request):
        calls.append(request)
        if request.url.path == '/open-apis/contact/v3/users/batch_get_id':
            assert request.headers['Authorization'] == 'Bearer tenant-test'
            assert request.url.params['user_id_type'] == 'open_id'
            assert json.loads(request.content) == {'mobiles': ['13800138000']}
            return httpx.Response(200, json={'code': 0, 'data': {'user_list': [
                {'mobile': '13800138000', 'user_id': 'ou_student'}]}})
        if request.url.path == '/open-apis/contact/v3/users/ou_student':
            assert request.headers['Authorization'] == 'Bearer tenant-test'
            return httpx.Response(200, json={'code': 0, 'data': {
                'user': {'status': {'is_activated': True}},
            }})
        raise AssertionError('organization-group access must not call the document collaborator API')
    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    result = feishu.grant({'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'},
                          {'member_type': 'mobile', 'member_id': '13800138000'})
    assert result == {'status': 'granted_via_group'}
    assert [request.url.path for request in calls] == [
        '/open-apis/contact/v3/users/batch_get_id',
        '/open-apis/contact/v3/users/ou_student',
    ]


def test_active_organization_member_uses_group_inherited_access_without_direct_document_grant(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == '/open-apis/contact/v3/users/batch_get_id':
            assert json.loads(request.content) == {'mobiles': ['13800138000']}
            return httpx.Response(200, json={'code': 0, 'data': {'user_list': [
                {'mobile': '13800138000', 'user_id': 'ou_student'},
            ]}})
        if request.url.path == '/open-apis/contact/v3/users/ou_student':
            return httpx.Response(200, json={'code': 0, 'data': {
                'user': {'status': {'is_activated': True}},
            }})
        raise AssertionError('group-inherited access must not call the document collaborator API')

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    result = feishu.grant({'url': 'https://my.feishu.cn/drive/folder/Folder123', 'permission': 'view'},
                          {'member_type': 'mobile', 'member_id': '13800138000'})
    assert result == {'status': 'granted_via_group'}
    assert [request.url.path for request in calls] == [
        '/open-apis/contact/v3/users/batch_get_id',
        '/open-apis/contact/v3/users/ou_student',
    ]


def test_resolved_but_unaccepted_member_waits_before_document_grant(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == '/open-apis/contact/v3/users/batch_get_id':
            return httpx.Response(200, json={'code': 0, 'data': {'user_list': [
                {'mobile': '13800138000', 'user_id': 'ou_student'},
            ]}})
        assert request.url.path == '/open-apis/contact/v3/users/ou_student'
        return httpx.Response(200, json={'code': 0, 'data': {
            'user': {'status': {'is_activated': False}},
        }})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    with pytest.raises(feishu.PendingAcceptance) as error:
        feishu.grant({'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'},
                     {'member_type': 'mobile', 'member_id': '13800138000'})
    assert error.value.user_id == 'ou_student'
    assert [request.url.path for request in calls] == [
        '/open-apis/contact/v3/users/batch_get_id',
        '/open-apis/contact/v3/users/ou_student',
    ]


def test_unlisted_phone_onboards_member_before_grant_when_auto_invite_is_enabled(monkeypatch):
    import json
    import uuid
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    monkeypatch.setattr(feishu.feishu_settings, 'onboarding', lambda: {
        'enabled': True, 'department_id': 'od_root', 'employee_type': 5,
    })
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == '/open-apis/contact/v3/users/batch_get_id':
            return httpx.Response(200, json={'code': 0, 'data': {'user_list': []}})
        if request.url.path == '/open-apis/contact/v3/users':
            assert request.url.params['user_id_type'] == 'open_id'
            assert request.url.params['department_id_type'] == 'open_department_id'
            assert str(uuid.UUID(request.url.params['client_token'])) == request.url.params['client_token']
            assert '13800138000' not in request.url.params['client_token']
            assert request.headers['Authorization'] == 'Bearer tenant-test'
            assert json.loads(request.content) == {
            'name': '8000', 'mobile': '+8613800138000', 'department_ids': ['od_root'],
                'employee_type': 5,
            }
            return httpx.Response(200, json={'code': 0, 'data': {'user': {'user_id': 'ou_student'}}})
        if request.url.path == '/open-apis/contact/v3/users/ou_student':
            return httpx.Response(200, json={'code': 0, 'data': {'user': {'status': {'is_activated': True}}}})
        raise AssertionError('organization-group access must not call the document collaborator API')

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    result = feishu.grant({'url': 'https://my.feishu.cn/drive/folder/Folder123', 'permission': 'view'},
                          {'member_type': 'mobile', 'member_id': '13800138000'})
    assert result == {'status': 'granted_via_group'}
    assert len(calls) == 3


def test_mobile_lookup_match_without_user_id_starts_onboarding_when_enabled(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {'app_id': 'cli-test', 'app_secret': 'secret'})
    monkeypatch.setattr(feishu.feishu_settings, 'onboarding', lambda: {
        'enabled': True, 'department_id': 'od_root', 'employee_type': 5,
    })
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith('batch_get_id'):
            assert json.loads(request.content) == {'mobiles': ['13800138000']}
            return httpx.Response(200, json={'code': 0, 'data': {
                'user_list': [{'mobile': '13800138000'}],
            }})
        if request.url.path == '/open-apis/contact/v3/users':
            assert json.loads(request.content)['mobile'] == '+8613800138000'
            return httpx.Response(200, json={'code': 0, 'data': {'user': {'user_id': 'ou_student'}}})
        return httpx.Response(200, json={'code': 0, 'data': {'user': {'status': {'is_activated': False}}}})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    with pytest.raises(feishu.PendingAcceptance):
        feishu.grant({'url': 'https://my.feishu.cn/drive/folder/Folder123', 'permission': 'view'},
                     {'member_type': 'mobile', 'member_id': '13800138000'})
    assert [request.url.path for request in calls] == ['/open-apis/contact/v3/users/batch_get_id',
        '/open-apis/contact/v3/users', '/open-apis/contact/v3/users/ou_student']


def test_unaccepted_invited_member_stays_pending_and_does_not_receive_document_grant(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'onboarding', lambda: {
        'enabled': True, 'department_id': 'od_root', 'employee_type': 5,
    })
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == '/open-apis/contact/v3/users/batch_get_id':
            return httpx.Response(200, json={'code': 0, 'data': {'user_list': []}})
        if request.url.path == '/open-apis/contact/v3/users':
            return httpx.Response(200, json={'code': 0, 'data': {'user': {'user_id': 'ou_student'}}})
        assert request.url.path == '/open-apis/contact/v3/users/ou_student'
        return httpx.Response(200, json={'code': 0, 'data': {'user': {'status': {'is_activated': False}}}})

    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    with pytest.raises(feishu.PendingAcceptance, match='组织邀请已发送') as error:
        feishu.grant({'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'},
                     {'member_type': 'mobile', 'member_id': '13800138000', 'name': '李同学'})
    assert error.value.user_id == 'ou_student'
    assert len(calls) == 3


@pytest.mark.parametrize('status,body,message', [
    (200, {'code': 0, 'data': {'user_list': []}}, '未找到'),
    (200, {'code': 0, 'data': {'user_list': [{'mobile': '13800138000'}]}}, '组织邀请'),
    (403, {'code': 99991672, 'msg': 'secret-from-provider'}, '权限'),
    (200, {'code': 0, 'data': {'user_list': [{'user_id': 'ou_one'}, {'user_id': 'ou_two'}]}}, '成员数量异常'),
    (200, {'code': 0, 'data': []}, '响应'),
])
def test_mobile_lookup_failure_never_calls_document_grant(monkeypatch, status, body, message):
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-secret')
    monkeypatch.setattr(feishu.feishu_settings, 'onboarding', lambda: {
        'enabled': False, 'department_id': '', 'employee_type': 5,
    })
    calls = []
    def handler(request):
        calls.append(request)
        assert request.url.path == '/open-apis/contact/v3/users/batch_get_id'
        return httpx.Response(status, json=body)
    client_factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    with pytest.raises(feishu.GrantError, match=message) as error:
        feishu.grant({'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'},
                     {'member_type': 'mobile', 'member_id': '13800138000'})
    assert len(calls) == 1
    assert 'secret' not in str(error.value)


@pytest.mark.parametrize('phone', ['13800138000', '+8613800138000', '+14155552671'])
def test_phone_recipient_accepts_domestic_and_international_numbers(phone):
    from app.services.package_benefits import FeishuRecipient
    assert FeishuRecipient(member_type='mobile', member_id=phone).member_id == phone


@pytest.mark.parametrize('phone', ['123', '13800138000\nother', 'someone@example.com', 'ou_student'])
def test_phone_recipient_rejects_invalid_numbers(phone):
    from app.services.package_benefits import FeishuRecipient
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        FeishuRecipient(member_type='mobile', member_id=phone)


def test_international_invitation_phone_does_not_require_email(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {'app_id': 'cli-test', 'app_secret': 'secret'})
    factory = httpx.Client
    def handle(request):
        body = json.loads(request.content)
        assert body['mobile'] == '+14155552671'
        assert body['name'] == '李同学'
        assert 'email' not in body
        return httpx.Response(200, json={'code': 0, 'data': {'user': {'user_id': 'ou_student'}}})
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(handle)))
    assert feishu._create_member('+14155552671', '李同学', None, {
        'department_id': 'od_root', 'employee_type': 5,
    }) == 'ou_student'


def test_unknown_phone_can_be_invited_without_manual_name(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {'app_id': 'cli-test', 'app_secret': 'secret'})
    factory = httpx.Client
    def handle(request):
        assert request.url.path == '/open-apis/contact/v3/users'
        body = json.loads(request.content)
        assert body['name'] == '1548'
        assert body['mobile'] == '+8618724061548'
        return httpx.Response(200, json={'code': 0, 'data': {'user': {'user_id': 'ou_student'}}})
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(handle)))
    assert feishu._create_member('18724061548', None, None, {
        'department_id': 'od_students', 'employee_type': 5,
    }) == 'ou_student'


def test_member_invitation_uses_configured_department_id_type(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    factory = httpx.Client

    def handler(request):
        assert request.url.params['department_id_type'] == 'department_id'
        assert json.loads(request.content)['department_ids'] == ['students']
        return httpx.Response(200, json={'code': 0, 'data': {'user': {'user_id': 'ou_student'}}})

    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(handler)))
    assert feishu._create_member('18724061548', '学员', None, {
        'department_id': 'students', 'department_id_type': 'department_id', 'employee_type': 5,
    }) == 'ou_student'


def test_invitation_error_includes_safe_provider_log_id(monkeypatch):
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(
        lambda _: httpx.Response(400, json={'code': 40001, 'msg': 'param error',
            'error': {'log_id': '20261202202530114594B55E667C2B8693'}}))))
    with pytest.raises(feishu.GrantError, match='请求参数校验失败') as error:
        feishu._create_member('18724061548', '学员061548', None, {
            'department_id': 'od_students', 'employee_type': 5,
        })
    assert '20261202202530114594B55E667C2B8693' in str(error.value)


def test_phone_match_without_member_id_invites_user_in_international_format(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-secret')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {'app_id': 'cli-test', 'app_secret': 'secret'})
    monkeypatch.setattr(feishu.feishu_settings, 'onboarding', lambda: {
        'enabled': True, 'department_id': 'od_students', 'employee_type': 5,
    })
    calls = []
    factory = httpx.Client
    def handle(request):
        calls.append(request.url.path)
        if request.url.path.endswith('batch_get_id'):
            return httpx.Response(200, json={'code': 0, 'data': {'user_list': [{'mobile': '13800138000'}]}})
        if request.url.path == '/open-apis/contact/v3/users':
            assert json.loads(request.content)['mobile'] == '+8613800138000'
            return httpx.Response(200, json={'code': 0, 'data': {'user': {'user_id': 'ou_student'}}})
        return httpx.Response(200, json={'code': 0, 'data': {'user': {'status': {'is_activated': False}}}})
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(handle)))
    with pytest.raises(feishu.PendingAcceptance):
        feishu.grant({'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'},
                     {'member_type': 'mobile', 'member_id': '13800138000'})
    assert calls == ['/open-apis/contact/v3/users/batch_get_id', '/open-apis/contact/v3/users',
                     '/open-apis/contact/v3/users/ou_student']


def test_invitation_error_ignores_malformed_provider_log_id(monkeypatch):
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(
        lambda _: httpx.Response(400, json={'code': 40001, 'msg': 'param error',
            'error': {'log_id': 'secret token'}}))))
    with pytest.raises(feishu.GrantError) as error:
        feishu._create_member('18724061548', '学员061548', None, {
            'department_id': 'od_students', 'employee_type': 5,
        })
    assert 'secret token' not in str(error.value)


@pytest.mark.parametrize(('code', 'message'), [
    (41001, '手机号已被当前组织成员使用'),
    (41002, '邮箱已被当前组织的其他成员使用'),
    (41003, '手机号与邮箱分别绑定了不同的飞书账号'),
    (41053, '用户已存在于当前组织'),
])
def test_invitation_conflicts_report_the_actual_feishu_reason(monkeypatch, code, message):
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(
        lambda _: httpx.Response(400, json={'code': code, 'msg': 'provider detail'}))))
    with pytest.raises(feishu.GrantError, match=message):
        feishu._create_member('18724061548', '学员061548', None, {
            'department_id': 'od_students', 'employee_type': 5,
        })


def test_existing_tenant_phone_is_resolved_again_instead_of_recreating_member(monkeypatch):
    import json
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {
        'app_id': 'cli-test', 'app_secret': 'app-secret',
    })
    monkeypatch.setattr(feishu.feishu_settings, 'onboarding', lambda: {
        'enabled': True, 'department_id': 'od_students', 'employee_type': 5,
    })
    monkeypatch.setattr(feishu.feishu_oauth, 'access_token', lambda: 'manager-token')
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith('batch_get_id'):
            count = calls.count(request.url.path)
            user_list = [] if count == 1 else [{'mobile': '18724061548', 'user_id': 'ou_existing'}]
            return httpx.Response(200, json={'code': 0, 'data': {'user_list': user_list}})
        if request.url.path == '/open-apis/contact/v3/users':
            return httpx.Response(400, json={'code': 41001, 'msg': 'mobile has already exist error'})
        if request.url.path.endswith('/ou_existing'):
            return httpx.Response(200, json={'code': 0, 'data': {'user': {'status': {'is_activated': True}}}})
        assert request.url.path.endswith('/members')
        body = json.loads(request.content)
        assert body['member_id'] == 'ou_existing'
        return httpx.Response(200, json={'code': 0})

    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(handler)))
    feishu.grant({'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'},
                 {'member_type': 'mobile', 'member_id': '18724061548'})
    assert calls.count('/open-apis/contact/v3/users') == 1
    assert calls.count('/open-apis/contact/v3/users/batch_get_id') == 2


def test_user_token_and_permissions_errors_never_leak_credentials(monkeypatch):
    from app.services import feishu_permissions as feishu
    monkeypatch.setenv('FEISHU_USER_ACCESS_TOKEN', 'private-user-token')
    client_factory = httpx.Client
    def handler(request):
        assert request.headers['Authorization'] == 'Bearer private-user-token'
        return httpx.Response(403, json={'code': 1063002, 'msg': 'private-user-token secret'})
    monkeypatch.setattr(feishu, '_client', lambda: client_factory(transport=httpx.MockTransport(handler)))
    with pytest.raises(feishu.GrantError) as error:
        feishu.grant({'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'},
                     {'member_type': 'openid', 'member_id': 'ou_test'})
    assert '1063002' in str(error.value)
    assert 'private-user-token' not in str(error.value)


def test_missing_credentials_are_reported_without_network(monkeypatch):
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu.feishu_settings, 'credentials', lambda: {'app_id': '', 'app_secret': ''})
    for name in ('FEISHU_APP_ID', 'FEISHU_APP_SECRET', 'FEISHU_USER_ACCESS_TOKEN'):
        monkeypatch.delenv(name, raising=False)
    feishu.clear_token_cache()
    with pytest.raises(feishu.GrantError, match='凭据'):
        feishu.grant({'url': 'https://my.feishu.cn/docx/Document123', 'permission': 'view'},
                     {'member_type': 'openid', 'member_id': 'ou_test'})


def test_chat_membership_checks_all_pages_and_member_ids(monkeypatch):
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    calls = []
    def handler(request):
        calls.append(request)
        assert request.method == 'GET'
        assert request.url.params['member_id_type'] == 'open_id'
        if request.url.params.get('page_token'):
            return httpx.Response(200, json={'code': 0, 'data': {
                'items': [{'member_id': 'ou_student'}], 'has_more': False}})
        return httpx.Response(200, json={'code': 0, 'data': {
            'items': [{'member_id': 'ou_other'}], 'has_more': True, 'page_token': 'page2'}})
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(handler)))
    assert feishu.is_chat_member('oc_classroom', 'ou_student') is True
    assert len(calls) == 2
    assert feishu.is_chat_member('oc_classroom', 'ou_missing') is False


@pytest.mark.parametrize('body', [
    {'code': 99991672}, {'code': 0, 'data': {}},
    {'code': 0, 'data': {'items': [{'unexpected': 'ou_student'}], 'has_more': False}},
])
def test_chat_membership_unknown_state_is_not_treated_as_absent(monkeypatch, body):
    from app.services import feishu_permissions as feishu
    monkeypatch.setattr(feishu, '_application_token', lambda: 'tenant-test')
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=body))))
    with pytest.raises(feishu.GrantError):
        feishu.is_chat_member('oc_classroom', 'ou_student')


def test_chat_add_does_not_ignore_rejected_member_ids(monkeypatch):
    from app.services import feishu_oauth, feishu_permissions as feishu
    monkeypatch.setattr(feishu_oauth, 'access_token', lambda: 'admin-token')
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={'code': 0, 'data': {'invalid_id_list': ['ou_student']}}))))
    with pytest.raises(feishu.GrantError):
        feishu.add_chat_member('oc_classroom', 'ou_student')


def test_chat_add_reports_operator_collaboration_action_for_232024(monkeypatch):
    from app.services import feishu_oauth, feishu_permissions as feishu
    monkeypatch.setattr(feishu_oauth, 'access_token', lambda: 'admin-token')
    factory = httpx.Client
    monkeypatch.setattr(feishu, '_client', lambda: factory(transport=httpx.MockTransport(
        lambda request: httpx.Response(400, json={'code': 232024, 'msg': 'private-provider-detail'}))))
    with pytest.raises(feishu.GrantError) as failure:
        feishu.add_chat_member('oc_classroom', 'ou_student')
    message = str(failure.value)
    assert '管理员账号' in message
    assert '飞书客户端' in message
    assert '协作权限' in message
    assert '232024' in message
    assert 'private-provider-detail' not in message
