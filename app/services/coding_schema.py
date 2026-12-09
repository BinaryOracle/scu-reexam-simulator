"""Independent coding catalog, submissions and atomic attendance/reward storage."""
import hashlib
import json
import time
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / 'assets' / 'coding'


def initialize_coding(db):
    """Create tables and insert missing stable catalog keys in the caller's transaction."""
    statements = [
        '''CREATE TABLE IF NOT EXISTS coding_stages(
            id TEXT PRIMARY KEY,title TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',
            position INTEGER NOT NULL CHECK(position>=0),active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)))''',
        '''CREATE TABLE IF NOT EXISTS coding_questions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,source_key TEXT UNIQUE,
            stage_id TEXT NOT NULL REFERENCES coding_stages(id),owner_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            title TEXT NOT NULL,topic TEXT NOT NULL DEFAULT '',difficulty INTEGER NOT NULL CHECK(difficulty BETWEEN 1 AND 5),
            stars INTEGER NOT NULL CHECK(stars BETWEEN 1 AND 5),position INTEGER NOT NULL CHECK(position>=0),
            statement TEXT NOT NULL DEFAULT '',samples TEXT NOT NULL DEFAULT '[]',reference_code TEXT NOT NULL DEFAULT '',
            reference_language TEXT NOT NULL DEFAULT 'cpp11',starter_codes TEXT NOT NULL DEFAULT '{}',source_url TEXT NOT NULL DEFAULT '',
            remote_problem_id TEXT NOT NULL DEFAULT '',remote_platform TEXT NOT NULL DEFAULT 'luogu' CHECK(remote_platform IN ('luogu','leetcode')),
            judge_mode TEXT NOT NULL CHECK(judge_mode IN ('luogu','samples')),
            source_info TEXT NOT NULL DEFAULT '{}',visibility TEXT NOT NULL CHECK(visibility IN ('public','private')),
            review_status TEXT NOT NULL CHECK(review_status IN ('draft','pending','approved','rejected')),
            review_reason TEXT NOT NULL DEFAULT '',reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            reviewed_at REAL,version INTEGER NOT NULL DEFAULT 1,content_version INTEGER NOT NULL DEFAULT 1,
            active INTEGER NOT NULL DEFAULT 1,
            deleted INTEGER NOT NULL DEFAULT 0,created REAL NOT NULL,updated REAL NOT NULL)''',
        '''CREATE TABLE IF NOT EXISTS coding_stage_questions(
            stage_id TEXT NOT NULL REFERENCES coding_stages(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES coding_questions(id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK(position>=0),display_title TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(stage_id,question_id))''',
        'CREATE INDEX IF NOT EXISTS coding_stage_questions_question ON coding_stage_questions(question_id)',
        'CREATE INDEX IF NOT EXISTS coding_questions_stage ON coding_questions(stage_id,deleted,active,visibility,position)',
        'CREATE INDEX IF NOT EXISTS coding_questions_owner ON coding_questions(owner_user_id,review_status)',
        '''CREATE TABLE IF NOT EXISTS coding_submissions(
            id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES coding_questions(id),question_version INTEGER NOT NULL,
            question_content_version INTEGER NOT NULL DEFAULT 0,
            question_title TEXT NOT NULL,judge_mode TEXT NOT NULL,remote_problem_id TEXT NOT NULL DEFAULT '',
            remote_platform TEXT NOT NULL DEFAULT 'luogu' CHECK(remote_platform IN ('luogu','leetcode')),
            remote_submission_id TEXT NOT NULL DEFAULT '',language TEXT NOT NULL,source TEXT NOT NULL,status TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',passed_cases INTEGER,total_cases INTEGER,created REAL NOT NULL,
            completed REAL,completed_date TEXT)''',
        '''CREATE TABLE IF NOT EXISTS coding_favorites(
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES coding_questions(id) ON DELETE CASCADE,
            created REAL NOT NULL,PRIMARY KEY(user_id,question_id))''',
        'CREATE INDEX IF NOT EXISTS coding_favorites_by_question ON coding_favorites(question_id,user_id)',
        '''CREATE TABLE IF NOT EXISTS coding_comments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER NOT NULL REFERENCES coding_questions(id) ON DELETE CASCADE,
            parent_id INTEGER REFERENCES coding_comments(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            body TEXT NOT NULL,pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0,1)),
            created REAL NOT NULL,updated REAL NOT NULL)''',
        'CREATE INDEX IF NOT EXISTS coding_comments_question ON coding_comments(question_id,pinned,created)',
        '''CREATE TABLE IF NOT EXISTS coding_comment_likes(
            comment_id INTEGER NOT NULL REFERENCES coding_comments(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created REAL NOT NULL,PRIMARY KEY(comment_id,user_id))''',
        'CREATE INDEX IF NOT EXISTS coding_comment_likes_by_user ON coding_comment_likes(user_id,comment_id)',
        'CREATE INDEX IF NOT EXISTS coding_submissions_progress ON coding_submissions(user_id,question_id,status,completed_date)',
        '''CREATE TABLE IF NOT EXISTS coding_daily(
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,date TEXT NOT NULL,
            question_id INTEGER NOT NULL REFERENCES coding_questions(id),created REAL NOT NULL,PRIMARY KEY(user_id,date))''',
        '''CREATE TABLE IF NOT EXISTS coding_checkins(
            id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            date TEXT NOT NULL,streak INTEGER NOT NULL,credits INTEGER NOT NULL DEFAULT 0,
            ledger_id INTEGER REFERENCES credit_ledger(id) ON DELETE SET NULL,UNIQUE(user_id,date))''',
        '''CREATE TABLE IF NOT EXISTS coding_reward_policies(
            id INTEGER PRIMARY KEY AUTOINCREMENT,questions_per_reward INTEGER NOT NULL CHECK(questions_per_reward>0),
            credits_per_reward INTEGER NOT NULL CHECK(credits_per_reward>0),active INTEGER NOT NULL CHECK(active IN (0,1)),
            created REAL NOT NULL,created_by INTEGER REFERENCES users(id) ON DELETE SET NULL)''',
        'CREATE UNIQUE INDEX IF NOT EXISTS coding_active_policy ON coding_reward_policies(active) WHERE active=1',
        '''CREATE TABLE IF NOT EXISTS coding_contribution_approvals(
            question_id INTEGER PRIMARY KEY REFERENCES coding_questions(id),
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            policy_id INTEGER NOT NULL REFERENCES coding_reward_policies(id),created REAL NOT NULL)''',
        '''CREATE TABLE IF NOT EXISTS coding_contribution_grants(
            id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            policy_id INTEGER NOT NULL REFERENCES coding_reward_policies(id),milestone INTEGER NOT NULL,
            credits INTEGER NOT NULL,ledger_id INTEGER REFERENCES credit_ledger(id) ON DELETE SET NULL,
            created REAL NOT NULL,UNIQUE(user_id,policy_id,milestone))''',
        '''CREATE TABLE IF NOT EXISTS coding_review_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,question_id INTEGER NOT NULL REFERENCES coding_questions(id),
            actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,event TEXT NOT NULL,
            version INTEGER NOT NULL,reason TEXT NOT NULL DEFAULT '',created REAL NOT NULL)''',
    ]
    for statement in statements:
        db.execute(statement)
    for table, column, declaration in (
        ('coding_stage_questions', 'display_title', "TEXT NOT NULL DEFAULT ''"),
        ('coding_questions', 'content_version', 'INTEGER NOT NULL DEFAULT 1'),
        ('coding_questions', 'starter_codes', "TEXT NOT NULL DEFAULT '{}'"),
        ('coding_questions', 'remote_platform', "TEXT NOT NULL DEFAULT 'luogu' CHECK(remote_platform IN ('luogu','leetcode'))"),
        # Earlier preview submissions do not identify which judge content was run.
        ('coding_submissions', 'question_content_version', 'INTEGER NOT NULL DEFAULT 0'),
        ('coding_submissions', 'remote_platform', "TEXT NOT NULL DEFAULT 'luogu' CHECK(remote_platform IN ('luogu','leetcode'))"),
    ):
        columns = {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
        if column not in columns:
            db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {declaration}')
    index_columns = [row['name'] for row in db.execute('PRAGMA index_info(coding_remote_submission)')]
    if index_columns and index_columns != ['remote_platform', 'remote_submission_id']:
        db.execute('DROP INDEX coding_remote_submission')
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS coding_remote_submission ON coding_submissions(remote_platform,remote_submission_id) WHERE remote_submission_id<>''")
    if not db.execute('SELECT 1 FROM coding_reward_policies LIMIT 1').fetchone():
        db.execute('INSERT INTO coding_reward_policies(questions_per_reward,credits_per_reward,active,created) VALUES (5,1,1,?)', (time.time(),))
    catalog_path = ASSETS / 'catalog.json'
    if not catalog_path.exists():
        return
    catalog = json.loads(catalog_path.read_text(encoding='utf-8'))
    for stage in catalog['stages']:
        db.execute('INSERT INTO coding_stages(id,title,description,position,active) VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING',
                   (stage['id'], stage['title'], stage.get('description', ''), stage['position'], stage.get('active', True)))
    fields = ('stage_id', 'title', 'topic', 'difficulty', 'stars', 'position', 'statement', 'samples',
              'reference_code', 'reference_language', 'starter_codes', 'source_url', 'remote_problem_id',
              'remote_platform', 'judge_mode', 'source_info')
    now = time.time()
    for item in catalog['questions']:
        values = {'topic': '', 'difficulty': 1, 'stars': 3, 'position': 0, 'statement': '', 'samples': [],
                  'reference_code': '', 'reference_language': 'cpp11', 'starter_codes': {}, 'source_url': '',
                  'remote_problem_id': '', 'remote_platform': 'luogu',
                  'judge_mode': 'samples', 'source_info': {}, **item, 'stage_id': item['stage_id']}
        values['source_info'] = item.get('source_info', item.get('source', {}))
        for key in ('samples', 'starter_codes', 'source_info'):
            values[key] = json.dumps(values[key], ensure_ascii=False)
        db.execute(f'''INSERT INTO coding_questions(source_key,{','.join(fields)},visibility,review_status,created,updated)
            VALUES (?,{','.join('?' for _ in fields)},'public','approved',?,?) ON CONFLICT(source_key) DO NOTHING''',
            (item['source_key'], *(values[key] for key in fields), now, now))
    revisions_path = ASSETS / 'local-statement-updates.json'
    if revisions_path.exists():
        previous_statements = json.loads(revisions_path.read_text(encoding='utf-8'))
        for item in catalog['questions']:
            previous_digest = previous_statements.get(item['source_key'])
            if not previous_digest or item.get('judge_mode', 'samples') != 'samples':
                continue
            row = db.execute('''SELECT id,statement FROM coding_questions
                WHERE source_key=? AND judge_mode='samples' AND deleted=0''', (item['source_key'],)).fetchone()
            if row and hashlib.sha256(row['statement'].encode('utf-8')).hexdigest() == previous_digest:
                # Editorial wording leaves the sample judge and solved progress intact.
                db.execute('''UPDATE coding_questions SET statement=?,version=version+1,updated=?
                    WHERE id=?''', (item['statement'], now, row['id']))
    for collection in catalog.get('collections', []):
        db.execute('''INSERT INTO coding_stages(id,title,description,position,active)
            SELECT ?,?,?,COALESCE(MAX(position),-1)+1,1 FROM coding_stages WHERE true
            ON CONFLICT(id) DO NOTHING''',
            (collection['id'], collection['title'], collection['description']))
        # Update the release-provided copy while preserving administrator edits.
        if collection['id'] == 'high-frequency-templates':
            db.execute('''UPDATE coding_stages SET description=?
                WHERE id=? AND description=?''',
                       (collection['description'], collection['id'],
                        '集中练习经典模版与常见考点；与原题单共用题目和学习进度。'))
        items = collection.get('items', collection.get('question_keys', []))
        normalized_items = []
        for item in items:
            if isinstance(item, str):
                normalized_items.append((item, ''))
            else:
                normalized_items.append((item['question_key'], item.get('display_title', '')))
        seen = set()
        ordered_items = [item for item in normalized_items
                         if not (item[0] in seen or seen.add(item[0]))]
        if collection['id'] == 'csp-historic':
            current_positions = {row['source_key']: row['position'] for row in db.execute('''
                SELECT q.source_key,m.position FROM coding_stage_questions m
                JOIN coding_questions q ON q.id=m.question_id WHERE m.stage_id=?''',
                (collection['id'],))}
            prior_keys = [key for key, _ in ordered_items if key in current_positions]
            prior_positions = {key: position for position, key in enumerate(prior_keys)}
            legacy_positions = collection.get('previous_positions', {})
            legacy_subset = {key: legacy_positions[key] for key in current_positions
                             if key in legacy_positions}
            # Reorder only an unchanged seed order, including the older overlapping imports.
            if current_positions and current_positions in (prior_positions, legacy_subset):
                for position, (key, _) in enumerate(ordered_items):
                    if key in current_positions:
                        db.execute('''UPDATE coding_stage_questions SET position=?
                            WHERE stage_id=? AND question_id=(SELECT id FROM coding_questions WHERE source_key=?)''',
                            (position, collection['id'], key))
        for position, (key, display_title) in enumerate(ordered_items):
            question = db.execute('SELECT id FROM coding_questions WHERE source_key=?', (key,)).fetchone()
            if question is None:
                raise ValueError(f'题单 {collection["id"]} 引用的题目不存在：{key}')
            db.execute('''INSERT INTO coding_stage_questions(stage_id,question_id,position,display_title)
                VALUES (?,?,?,?) ON CONFLICT(stage_id,question_id) DO UPDATE SET
                display_title=CASE WHEN coding_stage_questions.display_title=''
                    THEN excluded.display_title ELSE coding_stage_questions.display_title END''',
                (collection['id'], question['id'], position, display_title))
    # Remove a stray directory label shipped by the first CSP seed import.
    db.execute("""UPDATE coding_questions SET title=substr(title,1,length(title)-length(' - 题目列表'))
        WHERE source_key LIKE 'csp-%' AND title LIKE '% - 题目列表'""")
    db.execute("""UPDATE coding_stage_questions SET display_title=substr(display_title,1,length(display_title)-length(' - 题目列表'))
        WHERE stage_id='csp-historic' AND display_title LIKE '% - 题目列表'""")
