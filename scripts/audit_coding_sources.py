#!/usr/bin/env python3
"""Audit every stored coding/contest problem against fetched public originals; preview unless --apply."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.services.coding_sources import SOURCE_FIELDS, source_target, restore_source

JSON_FIELDS = {'samples', 'starter_codes', 'source_info'}
CONTENT_FIELDS = {'statement', 'samples', 'starter_codes', 'reference_code', 'judge_mode',
                  'remote_platform', 'remote_problem_id'}


def decoded(row):
    """Read existing durable JSON fields without silently replacing invalid data."""
    item = dict(row)
    for key in JSON_FIELDS:
        if isinstance(item.get(key), str):
            item[key] = json.loads(item[key])
    return item


def changes_for(row, cache):
    """Resolve all remote content together; sample-only exercises without supported originals remain local."""
    item = decoded(row)
    if item.get('deleted'):
        return {}, 'archived'
    target = source_target(item)
    if target is None:
        if not item['statement'].strip() or not item['samples']:
            raise ValueError('本地练习缺少题面或公开样例')
        return {}, 'local_reference' if item.get('source_url') else 'local_exercise'
    key = ':'.join(target)
    original = cache.get(key)
    if not original or original.get('error'):
        raise ValueError('缺少已抓取的官方内容：' + key)
    if not original['statement'].strip():
        raise ValueError('原题正文为空：' + key)
    if original['remote_platform'] != target[0] or original['remote_problem_id'] != target[1]:
        raise ValueError('原题缓存标识不一致：' + key)
    if target[0] == 'leetcode' and (not original.get('starter_codes') or not original.get('source_info', {}).get('question_id')):
        raise ValueError('原题缺少平台提交模板或题目编号：' + key)
    restored = restore_source(item, original)
    changes = {key: restored[key] for key in SOURCE_FIELDS if restored.get(key, '') != item.get(key, '')}
    return changes, 'original:' + key


def contest_changes(row, cache):
    """Keep competition scoring and hidden tests while repairing public platform fields."""
    if row['remote_platform'] not in ('luogu', 'leetcode'):
        if not row['statement'].strip():
            raise ValueError('本地比赛题缺少题面')
        return {}, 'local_contest'
    key = row['remote_platform'] + ':' + row['remote_problem_id']
    original = cache.get(key)
    if not original or original.get('error') or not original.get('statement', '').strip():
        raise ValueError('缺少比赛题官方内容：' + key)
    old = decoded(row)
    info = dict(old['source_info']); info.update(original.get('source_info', {}))
    desired = {key: original[key] for key in ('title', 'statement', 'samples')}
    desired.update(starter_codes=original.get('starter_codes', {}), source_info=info)
    first = original['samples'][0] if original['samples'] else {'input': '', 'output': ''}
    desired.update(sample_input=first['input'], sample_output=first['output'])
    return {key: value for key, value in desired.items() if old[key] != value}, 'original:' + key


def plan(snapshot, cache):
    """Include an explicit audit entry for every row, including unchanged and local rows."""
    report = []
    mutations = []
    for table, check in (('coding_questions', changes_for), ('problems', contest_changes)):
        for row in snapshot.get(table, []):
            entry = {'table': table, 'id': row['id'], 'title': row['title']}
            try:
                changes, kind = check(row, cache)
                entry.update(kind=kind, fields=sorted(changes), status='repair' if changes else 'verified')
                if changes:
                    mutations.append((table, row, changes))
            except (ValueError, KeyError, TypeError) as error:
                entry.update(status='error', error=str(error))
            report.append(entry)
    return report, mutations


def snapshot_database(db):
    return {table: [dict(row) for row in db.execute('SELECT * FROM ' + table + ' ORDER BY id')]
            for table in ('coding_questions', 'problems')}


def refresh_cache(snapshot, cache):
    """Fetch public originals with two concurrent requests; failures remain visible to the audit."""
    from app.services import coding_platforms
    keys = set(cache)
    for row in snapshot.get('coding_questions', []):
        if not row.get('deleted') and (target := source_target(decoded(row))):
            keys.add(':'.join(target))
    for row in snapshot.get('problems', []):
        if row['remote_platform'] in ('luogu', 'leetcode'):
            keys.add(row['remote_platform'] + ':' + row['remote_problem_id'])
    def fetch(key):
        try:
            item = coding_platforms.problem(*key.split(':', 1))
            item.pop('statement_html', None)
            item['fetched_at'] = datetime.now(timezone.utc).isoformat()
            return key, item
        except coding_platforms.CATALOG_ERRORS as error:
            return key, {**cache.get(key, {}), 'error': str(error)}
    result = dict(cache)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(fetch, key) for key in sorted(keys)]
        for index, future in enumerate(as_completed(futures), 1):
            key, item = future.result()
            result[key] = item
            if index % 25 == 0:
                print(f'Fetched {index}/{len(futures)}', flush=True)
    return result


def fingerprint(row):
    return hashlib.sha256(json.dumps(dict(row), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def apply_database(db, mutations):
    """Abort atomically if any audited row changed; retain IDs and immutable submission snapshots."""
    db.execute('BEGIN IMMEDIATE')
    try:
        for table, before, changes in mutations:
            current = db.execute('SELECT * FROM ' + table + ' WHERE id=?', (before['id'],)).fetchone()
            if current is None or fingerprint(current) != fingerprint(before):
                raise ValueError(f'{table} #{before["id"]} 已修改，取消全部修复，请重新检查')
            values = {key: json.dumps(value, ensure_ascii=False) if key in JSON_FIELDS else value
                      for key, value in changes.items()}
            assignments = [key + '=?' for key in values]
            if table == 'coding_questions':
                assignments.extend(['version=version+1', 'content_version=content_version+?', 'updated=?'])
                args = [*values.values(), int(bool(CONTENT_FIELDS.intersection(changes))), time.time(), before['id']]
            else:
                args = [*values.values(), before['id']]
            db.execute('UPDATE ' + table + ' SET ' + ','.join(assignments) + ' WHERE id=?', args)
        db.commit()
    except BaseException:
        db.rollback()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=ROOT / 'app/assets/coding/official-cache.json')
    parser.add_argument('--snapshot', type=Path, help='只检查指定导出文件，不访问数据库')
    parser.add_argument('--database', type=Path, help='默认使用 SCU_CONFIG 中的数据库')
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--refresh', action='store_true', help='重新获取官方题面；任何当前原题抓取失败都会阻止写入数据库')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if args.apply and args.snapshot:
        parser.error('--snapshot 不能与 --apply 同用')
    cache = json.loads(args.cache.read_text())
    db = None
    try:
        if args.snapshot:
            snapshot = json.loads(args.snapshot.read_text())
        else:
            from app.config import load_config
            path = args.database or Path(load_config()['app']['database'])
            db = sqlite3.connect('file:' + str(path.resolve()) + '?mode=rw', uri=True, timeout=30)
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            snapshot = snapshot_database(db)
        if args.refresh:
            cache = refresh_cache(snapshot, cache)
            temporary = args.cache.with_suffix('.json.tmp')
            temporary.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + '\n')
            temporary.replace(args.cache)
        report, mutations = plan(snapshot, cache)
        errors = [entry for entry in report if entry['status'] == 'error']
        output = {'audited_at': datetime.now(timezone.utc).isoformat(), 'applied': False,
                  'summary': dict(Counter(entry['status'] for entry in report)), 'entries': report}
        if args.apply and not errors:
            backup = path.parent / 'backups' / ('coding-source-audit-' + time.strftime('%Y%m%d-%H%M%S') + '.db')
            backup.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(backup) as saved:
                db.backup(saved)
            apply_database(db, mutations)
            after, pending = plan(snapshot_database(db), cache)
            if pending or any(entry['status'] == 'error' for entry in after):
                raise RuntimeError('修复后核对未通过，数据库备份：' + str(backup))
            output.update(applied=True, backup=str(backup), verification=dict(Counter(entry['status'] for entry in after)))
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({key: value for key, value in output.items() if key != 'entries'}, ensure_ascii=False))
        if errors:
            raise SystemExit('发现无法确认的题目，未执行任何数据库修改，详见报告')
    finally:
        if db is not None:
            db.close()


if __name__ == '__main__':
    main()
