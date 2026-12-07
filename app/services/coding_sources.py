"""Resolve supported original links and restore platform content as one consistent unit."""
import hashlib
import json
import re
from urllib.parse import urlsplit


# These template chapters contained links to a different problem in the same topic.
SOURCE_CORRECTIONS = {
    'template-26-14': ('leetcode', 'combination-sum-ii'),
    'template-84-47': ('luogu', 'P1596'),
    'template-84-79': ('leetcode', 'surrounded-regions'),
    'template-90-51': ('leetcode', 'course-schedule-ii'),
}
SOURCE_FIELDS = ('title', 'statement', 'samples', 'starter_codes', 'source_url',
                 'remote_platform', 'remote_problem_id', 'judge_mode', 'source_info',
                 'reference_code')


def linked_problem(value):
    """Recognize public problem URLs, including description, submission and solution links."""
    try:
        url = urlsplit(value or '')
        port = url.port
    except ValueError:
        return None
    if url.scheme not in ('http', 'https') or url.username or url.password or port not in (None, 80, 443):
        return None
    hosts = {'leetcode.cn': 'leetcode', 'www.luogu.com.cn': 'luogu', 'luogu.com.cn': 'luogu'}
    platform = hosts.get(url.hostname)
    if not platform:
        return None
    pattern = r'^/problems/([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)(?:/|$)' if platform == 'leetcode' else r'^/problem/([A-Za-z][A-Za-z0-9_-]{0,31})(?:/|$)'
    match = re.match(pattern, url.path)
    if not match:
        return None
    return platform, match[1] if platform == 'leetcode' else match[1].upper()


def source_target(item):
    """Choose the recorded original; known erroneous template references have explicit repairs."""
    correction = SOURCE_CORRECTIONS.get(item.get('source_key')) if item.get('judge_mode') == 'samples' else None
    if correction:
        return correction
    linked = linked_problem(item.get('source_url', ''))
    if linked:
        return linked
    if item.get('judge_mode') == 'luogu' and item.get('remote_platform') in ('luogu', 'leetcode') and item.get('remote_problem_id'):
        return item['remote_platform'], item['remote_problem_id']
    return None


def restore_source(item, original):
    """Replace adapted content, samples and templates together, retaining teaching placement and history IDs."""
    result = dict(item)
    info = dict(item.get('source_info') or {})
    changed_format = (item.get('judge_mode') != 'luogu' or item.get('remote_platform', 'luogu') != original['remote_platform']
                      or item.get('remote_problem_id') != original['remote_problem_id'])
    if changed_format:
        info['previous_title'] = item.get('title', '')
        info['input_format_revision'] = original['remote_platform'] + ':' + original['remote_problem_id']
        for key in ('pdf_reference_code', 'pdf_reference_kind', 'reference_kind', 'reference_note'):
            info.pop(key, None)
        # Adapted standard-input programs are incompatible with the original function template.
        result['reference_code'] = ''
    info.update(original.get('source_info') or {})
    for key in ('title', 'statement', 'samples', 'source_url', 'remote_platform', 'remote_problem_id', 'judge_mode'):
        result[key] = original[key]
    result['starter_codes'] = original.get('starter_codes', {})
    info['kind'] = 'remote_problem'
    info['sample_origin'] = original['remote_platform'] + '_public_problem_page'
    info['canonical_source'] = {
        'platform': original['remote_platform'], 'problem_id': original['remote_problem_id'],
        'content_sha256': hashlib.sha256(json.dumps({key: result[key] for key in
            ('statement', 'samples', 'starter_codes')}, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
    }
    result['source_info'] = info
    return result
