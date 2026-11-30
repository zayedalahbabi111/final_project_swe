import os
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, university_id TEXT UNIQUE NOT NULL,
 display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('student','club_admin','moderator')),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
 expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS communities (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT NOT NULL,
 created_by INTEGER NOT NULL REFERENCES users(id), created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS memberships (
 user_id INTEGER REFERENCES users(id), community_id INTEGER REFERENCES communities(id),
 role TEXT NOT NULL CHECK(role IN ('member','admin')),
 joined_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(user_id,community_id)
);
CREATE TABLE IF NOT EXISTS posts (
 id INTEGER PRIMARY KEY, author_id INTEGER NOT NULL REFERENCES users(id),
 community_id INTEGER REFERENCES communities(id), audience_type TEXT NOT NULL,
 content TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('draft','published','removed','deleted')),
 kind TEXT NOT NULL CHECK(kind IN ('post','announcement')),
 comments_enabled INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 0,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
 CHECK((audience_type='UNIVERSITY' AND community_id IS NULL) OR
       (audience_type='COMMUNITY' AND community_id IS NOT NULL)),
 CHECK(kind='post' OR community_id IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS comments (
 id INTEGER PRIMARY KEY, post_id INTEGER NOT NULL REFERENCES posts(id),
 author_id INTEGER NOT NULL REFERENCES users(id), content TEXT NOT NULL,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP, status TEXT DEFAULT 'published'
);
CREATE TABLE IF NOT EXISTS reports (
 id INTEGER PRIMARY KEY, reporter_id INTEGER NOT NULL REFERENCES users(id),
 target_type TEXT NOT NULL CHECK(target_type IN ('post','comment')),
 target_id INTEGER NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
 created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS moderation_decisions (
 id INTEGER PRIMARY KEY, report_id INTEGER UNIQUE NOT NULL REFERENCES reports(id),
 moderator_id INTEGER NOT NULL REFERENCES users(id), decision TEXT NOT NULL,
 reason TEXT NOT NULL, decided_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS appeals (
 id INTEGER PRIMARY KEY, report_id INTEGER UNIQUE NOT NULL REFERENCES reports(id),
 appellant_id INTEGER NOT NULL REFERENCES users(id), reason TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'open', reviewer_id INTEGER REFERENCES users(id),
 resolution_reason TEXT, resolved_at TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_posts_audience ON posts(community_id,status);
CREATE INDEX IF NOT EXISTS idx_reports_status ON reports(status);
"""

def connect(path=None):
    db = sqlite3.connect(path or os.getenv("UNIBOARD_DB", "backend/uniboard.sqlite3"), timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db

def initialize(path=None):
    with database(path) as db:
        db.executescript(SCHEMA)

@contextmanager
def database(path=None):
    db = connect(path)
    try:
        # Serialize read/check/write operations to prevent authorization and version races.
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
