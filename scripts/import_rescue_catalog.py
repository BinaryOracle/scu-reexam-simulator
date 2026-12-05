#!/usr/bin/env python3
"""Preview or apply the rescue PDF import to an explicitly selected existing lesson."""
import argparse
import json
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import load_config
from app.db import connect
from app.services.rescue_catalog import import_collection, load_manifest, plan_import, render_markdown


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--course-id', type=int, required=True)
    parser.add_argument('--lesson-id', type=int, required=True)
    parser.add_argument('--asset-id', type=int, required=True, help='已有小节 MD 正文的素材 ID')
    parser.add_argument('--algorithm-course-id', type=int, required=True)
    parser.add_argument('--apply', action='store_true', help='默认仅检查；传入此参数才写入')
    args = parser.parse_args()
    created_file = None
    try:
        with connect() as db:
            db.execute('BEGIN IMMEDIATE' if args.apply else 'BEGIN')
            lesson = db.execute('SELECT * FROM course_lessons WHERE id=? AND course_id=?',
                                (args.lesson_id, args.course_id)).fetchone()
            asset = db.execute('''SELECT * FROM course_assets WHERE id=? AND lesson_id=? AND course_id=?
                AND kind='document' AND mime_type IN ('text/markdown','text/x-markdown')''',
                               (args.asset_id, args.lesson_id, args.course_id)).fetchone()
            algorithm = db.execute('SELECT title FROM live_courses WHERE id=?', (args.algorithm_course_id,)).fetchone()
            if not lesson or not asset or not algorithm:
                raise ValueError('指定课程、小节、MD 素材或算法课程不匹配；未执行导入')
            manifest = load_manifest()
            plan = plan_import(db, manifest)
            report = {'apply': args.apply, 'lesson': lesson['title'], 'total': len(plan),
                      'created': [q['id'] for q in plan if q['question_id'] is None],
                      'reused': sum(q['question_id'] is not None for q in plan)}
            if args.apply:
                result = import_collection(db, manifest, course_title=algorithm['title'])
                body = render_markdown(manifest, result['question_ids']).encode('utf-8')
                directory = Path(load_config()['course_media']['directory']) / 'assets'
                directory.mkdir(parents=True, exist_ok=True)
                previous = directory / asset['storage_name']
                if not previous.is_file():
                    raise ValueError('原 MD 素材文件不存在；取消导入')
                if previous.read_bytes() != body:
                    created_file = directory / (secrets.token_hex(24) + '.md')
                    with created_file.open('xb') as output:
                        created_file.chmod(0o600)
                        output.write(body)
                    db.execute('UPDATE course_assets SET storage_name=?,size=? WHERE id=?',
                               (created_file.name, len(body), args.asset_id))
                report['markdown_bytes'] = len(body)
                report['asset_id'] = args.asset_id
        # Keep the original media file as a recoverable copy; no existing file is overwritten.
    except BaseException:
        if created_file is not None:
            created_file.unlink(missing_ok=True)
        raise
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
