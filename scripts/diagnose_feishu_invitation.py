"""Probe Feishu APIs independently; only --invite creates an organization member."""
import argparse
import hashlib
import hmac
import json
import re

import httpx

from app.services import feishu_settings


API = 'https://open.feishu.cn/open-apis'


def report(label, response):
    """Print provider diagnostics without authorization headers or contact details."""
    payload = response.json()
    error = payload.get('error') or {}
    print(json.dumps({'step': label, 'http': response.status_code,
                      'code': payload.get('code'), 'msg': payload.get('msg'),
                      'log_id': error.get('log_id') or response.headers.get('x-tt-logid')},
                     ensure_ascii=False))
    if not response.is_success or payload.get('code') != 0:
        raise RuntimeError(f'{label}: API rejected the request; see code and log_id above')
    return payload.get('data') or {}


def main(argv=None):
    """Run read-only checks, optionally send one explicitly requested invitation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mobile', required=True, help='Mainland China mobile number')
    parser.add_argument('--invite', action='store_true', help='Actually invite this mobile into the organization')
    args = parser.parse_args(argv)
    if not re.fullmatch(r'1\d{10}', args.mobile):
        parser.error('--mobile must contain exactly 11 Mainland China mobile digits')
    credentials = feishu_settings.credentials()
    policy = feishu_settings.onboarding()
    if not credentials['app_id'] or not credentials['app_secret']:
        parser.error('Feishu application credentials are not configured')
    if not policy['department_id']:
        parser.error('A target onboarding department must be configured')
    with httpx.Client(timeout=20, trust_env=False, follow_redirects=False) as client:
        response = client.post(f'{API}/auth/v3/tenant_access_token/internal', json=credentials)
        report('application_token', response)
        token = response.json().get('tenant_access_token')
        if not token:
            raise RuntimeError('Token API did not return tenant_access_token')
        client.headers.update({'Authorization': f'Bearer {token}',
                               'Content-Type': 'application/json; charset=utf-8'})
        tenant = report('tenant', client.get(f'{API}/tenant/v2/tenant/query'))['tenant']
        print(json.dumps({'tenant_name': tenant.get('name'), 'tenant_tag': tenant.get('tenant_tag'),
                          'tenant_edition': {0: 'team', 2: 'personal'}.get(tenant.get('tenant_tag'), 'unknown')},
                         ensure_ascii=False))
        if tenant.get('tenant_tag') == 2:
            print('Personal tenant detected. Organization invitations require a team account; '
                  'a department alone does not establish a team. See docs/feishu-invitation-diagnostics.md.')
        department = report('department', client.get(
            f"{API}/contact/v3/departments/{policy['department_id']}",
            params={'department_id_type': policy['department_id_type']}))['department']
        if department.get('status', {}).get('is_deleted'):
            raise RuntimeError('Configured department is deleted')
        print(json.dumps({'department_name': department.get('name'),
                          'member_count': department.get('member_count')}, ensure_ascii=False))
        types = report('employee_types', client.get(f'{API}/contact/v3/employee_type_enums',
                                                   params={'page_size': 100}))
        available = types.get('items', [])
        selected = next((item for item in available
                         if str(item.get('enum_value')) == str(policy['employee_type'])), None)
        print(json.dumps({'employee_type': policy['employee_type'],
                          'employee_type_name': selected.get('content') if selected else None,
                          'employee_type_status': selected.get('enum_status') if selected else None},
                         ensure_ascii=False))
        if selected is None or selected.get('enum_status') != 1:
            raise RuntimeError('Configured employee type is absent or inactive')
        lookup = report('mobile_lookup', client.post(f'{API}/contact/v3/users/batch_get_id',
            params={'user_id_type': 'open_id'}, json={'mobiles': [args.mobile]}))
        matches = [u for u in lookup.get('user_list', []) if u.get('user_id')]
        if matches:
            user_id = matches[0]['user_id']
            print('Existing organization member resolved; no invitation sent.')
        elif not args.invite:
            print('No organization member resolved. Read-only checks finished; no invitation sent.')
            return 0
        else:
            body = {'name': f'Student{args.mobile[-6:]}', 'mobile': args.mobile,
                    'department_ids': [policy['department_id']], 'employee_type': policy['employee_type']}
            canonical = json.dumps(body, sort_keys=True, separators=(',', ':'))
            key = hmac.new(credentials['app_secret'].encode(), canonical.encode(), hashlib.sha256).hexdigest()
            print('Sending one organization invitation; this does not add a personal friend.')
            created = report('create_member', client.post(f'{API}/contact/v3/users',
                params={'user_id_type': 'open_id', 'department_id_type': policy['department_id_type'],
                        'client_token': f'diagnostic-{key[:32]}'}, json=body))
            user_id = created.get('user', {}).get('user_id')
            if not user_id:
                raise RuntimeError('Create API succeeded but did not return a member ID; grant remains unverified')
            print('Create API returned a member ID; checking activation next.')
        info = report('member_activation', client.get(f'{API}/contact/v3/users/{user_id}',
                                                     params={'user_id_type': 'open_id'}))
        active = info.get('user', {}).get('status', {}).get('is_activated') is True
        print(json.dumps({'member_activated': active, 'document_grant_tested': False}))
        return 0 if active else 2


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except RuntimeError as error:
        print(f'Diagnostic failed: {error}. No document grant was attempted.')
        raise SystemExit(1) from None
    except (httpx.HTTPError, ValueError, KeyError) as error:
        # HTTP exception strings can include contact identifiers in query URLs.
        print(f'Diagnostic failed ({type(error).__name__}); no document grant was attempted.')
        raise SystemExit(1) from None
