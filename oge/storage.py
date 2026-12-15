"""Репозиторий SQLite. JSON-снимки отделяют попытку от будущих шаблонов."""
from contextlib import contextmanager
import json
import sqlite3


SCHEMA = '''
CREATE TABLE IF NOT EXISTS teachers (
 id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tests (
 id TEXT PRIMARY KEY, teacher_id INTEGER NOT NULL REFERENCES teachers(id),
 title TEXT NOT NULL, tasks TEXT NOT NULL, config TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS attempts (
 id TEXT PRIMARY KEY, test_id TEXT REFERENCES tests(id), name TEXT NOT NULL,
 tasks TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'in_progress'
 CHECK(state IN ('in_progress','submitted')), result TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, submitted_at TEXT);
'''

RESULTS_SQL = """SELECT * FROM attempts WHERE test_id=? AND state='submitted'
ORDER BY submitted_at DESC, rowid ASC"""
RESULTS_INDEX = """CREATE INDEX IF NOT EXISTS attempts_completed_order
ON attempts(test_id, submitted_at DESC) WHERE state='submitted'"""


class SQLiteRepository:
    def __init__(self, path):
        self._path = str(path)
        with self.connection() as db:
            db.executescript(SCHEMA)
            db.execute(RESULTS_INDEX)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self._path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def teacher(self, username):
        with self.connection() as db:
            row = db.execute('SELECT * FROM teachers WHERE username=?', (username,)).fetchone()
            return dict(row) if row else None

    def add_teacher(self, username, password_hash):
        with self.connection() as db:
            return db.execute('INSERT INTO teachers(username,password_hash) VALUES(?,?)',
                              (username, password_hash)).lastrowid

    def save_test(self, token, teacher_id, title, tasks, config):
        with self.connection() as db:
            db.execute('INSERT INTO tests(id,teacher_id,title,tasks,config) VALUES(?,?,?,?,?)',
                       (token, teacher_id, title, json.dumps(tasks, ensure_ascii=False), json.dumps(config)))

    def get_test(self, token):
        with self.connection() as db:
            row = db.execute('SELECT * FROM tests WHERE id=?', (token,)).fetchone()
        return self._decode(row)

    def list_tests(self, teacher_id):
        with self.connection() as db:
            return [dict(r) for r in db.execute('SELECT id,title,created_at FROM tests WHERE teacher_id=? ORDER BY created_at DESC', (teacher_id,))]

    def save_attempt(self, token, test_id, name, tasks):
        with self.connection() as db:
            db.execute('INSERT INTO attempts(id,test_id,name,tasks) VALUES(?,?,?,?)',
                       (token, test_id, name, json.dumps(tasks, ensure_ascii=False)))

    def get_attempt(self, token):
        with self.connection() as db:
            row = db.execute('SELECT * FROM attempts WHERE id=?', (token,)).fetchone()
        return self._decode(row)

    def submit(self, token, result):
        with self.connection() as db:
            changed = db.execute("UPDATE attempts SET state='submitted',result=?,submitted_at=CURRENT_TIMESTAMP WHERE id=? AND state='in_progress'",
                                 (json.dumps(result, ensure_ascii=False), token)).rowcount
            return changed == 1

    def results(self, test_id):
        with self.connection() as db:
            rows = db.execute(RESULTS_SQL, (test_id,)).fetchall()
        return [self._decode(r) for r in rows]

    @staticmethod
    def _decode(row):
        if row is None:
            return None
        data = dict(row)
        for key in ('tasks', 'config', 'result'):
            if data.get(key) is not None:
                data[key] = json.loads(data[key])
        return data
