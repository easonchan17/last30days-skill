"""SQLite evidence store: schema, migration and the connection factory.

The database holds four kinds of records and keeps them apart:

- research design: categories, games, runs, questions, search queries;
- original evidence as collected from a platform (``sources``, ``threads``,
  ``comments``, ``reply_relations``) — never modified by AI output;
- AI-generated content (``translations``, ``findings``) in separate tables that
  only reference originals by id;
- bookkeeping (tags, API usage, sync log, local tool state).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .engine import engine_module

SCHEMA_VERSION = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS platforms (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('auto', 'opt-in', 'manual')),
    hosts_json TEXT NOT NULL,
    access_method TEXT NOT NULL,
    auth_kind TEXT NOT NULL,
    risk_note TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS game_categories (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    name_zh TEXT NOT NULL,
    definition TEXT NOT NULL DEFAULT '',
    core_traits_json TEXT NOT NULL DEFAULT '[]',
    boundaries TEXT NOT NULL DEFAULT '',
    adjacent_genres_json TEXT NOT NULL DEFAULT '[]',
    cross_genres_json TEXT NOT NULL DEFAULT '[]',
    classification_basis TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES game_categories(id),
    name_official TEXT NOT NULL,
    names_json TEXT NOT NULL DEFAULT '{}',
    steam_appid INTEGER,
    selection_reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'adopted' CHECK (status IN ('adopted', 'candidate', 'excluded')),
    created_at TEXT NOT NULL,
    UNIQUE (category_id, name_official)
);

CREATE TABLE IF NOT EXISTS research_runs (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    category_id INTEGER REFERENCES game_categories(id),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'finished')),
    window_days INTEGER,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS run_games (
    run_id INTEGER NOT NULL REFERENCES research_runs(id),
    game_id INTEGER NOT NULL REFERENCES games(id),
    PRIMARY KEY (run_id, game_id)
);

CREATE TABLE IF NOT EXISTS research_questions (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES research_runs(id),
    game_id INTEGER REFERENCES games(id),
    dimension TEXT NOT NULL,
    text_zh TEXT NOT NULL,
    text_en TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search_queries (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES research_runs(id),
    game_id INTEGER REFERENCES games(id),
    question_id INTEGER REFERENCES research_questions(id),
    language TEXT NOT NULL,
    text TEXT NOT NULL,
    intent TEXT NOT NULL DEFAULT 'discovery',
    origin TEXT NOT NULL DEFAULT 'model',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    UNIQUE (run_id, language, text)
);

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES research_runs(id),
    game_id INTEGER REFERENCES games(id),
    platform_key TEXT NOT NULL REFERENCES platforms(key),
    kind TEXT NOT NULL,
    external_ref TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    query_id INTEGER REFERENCES search_queries(id),
    access_method TEXT NOT NULL,
    completeness TEXT NOT NULL DEFAULT 'unknown',
    access_limit TEXT NOT NULL DEFAULT '',
    result_count INTEGER,
    collected_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS threads (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id),
    run_id INTEGER NOT NULL REFERENCES research_runs(id),
    game_id INTEGER REFERENCES games(id),
    platform_key TEXT NOT NULL REFERENCES platforms(key),
    kind TEXT NOT NULL,
    external_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    body_text TEXT NOT NULL DEFAULT '',
    community TEXT NOT NULL DEFAULT '',
    author_key TEXT NOT NULL DEFAULT '',
    author_display TEXT NOT NULL DEFAULT '',
    published_at TEXT,
    collected_at TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT '',
    stats_json TEXT NOT NULL DEFAULT '{}',
    access_method TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'removed', 'unavailable')),
    last_verified_at TEXT,
    removed_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_threads_platform_external
    ON threads(platform_key, external_id);
CREATE INDEX IF NOT EXISTS idx_threads_run ON threads(run_id);

CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY,
    thread_id INTEGER NOT NULL REFERENCES threads(id),
    platform_key TEXT NOT NULL REFERENCES platforms(key),
    external_id TEXT NOT NULL,
    parent_external_id TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    parent_comment_id INTEGER REFERENCES comments(id),
    root_comment_id INTEGER REFERENCES comments(id),
    depth INTEGER NOT NULL DEFAULT 0,
    body_text TEXT NOT NULL,
    author_key TEXT NOT NULL DEFAULT '',
    author_display TEXT NOT NULL DEFAULT '',
    published_at TEXT,
    collected_at TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT '',
    like_count INTEGER,
    stats_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'removed', 'unavailable')),
    last_verified_at TEXT,
    removed_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_comments_platform_external
    ON comments(platform_key, external_id);
CREATE INDEX IF NOT EXISTS idx_comments_thread ON comments(thread_id);

CREATE TABLE IF NOT EXISTS reply_relations (
    thread_id INTEGER NOT NULL REFERENCES threads(id),
    parent_comment_id INTEGER REFERENCES comments(id),
    child_comment_id INTEGER NOT NULL REFERENCES comments(id),
    relation_kind TEXT NOT NULL DEFAULT 'reply',
    PRIMARY KEY (thread_id, child_comment_id, relation_kind)
);

CREATE TABLE IF NOT EXISTS translations (
    id INTEGER PRIMARY KEY,
    entity_kind TEXT NOT NULL CHECK (entity_kind IN ('thread', 'comment')),
    entity_id INTEGER NOT NULL,
    target_language TEXT NOT NULL,
    text TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (entity_kind, entity_id, target_language)
);

CREATE TABLE IF NOT EXISTS evidence_tags (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES research_runs(id),
    game_id INTEGER REFERENCES games(id),
    name TEXT NOT NULL,
    dimension TEXT,
    polarity TEXT CHECK (polarity IN ('support', 'oppose', 'neutral') OR polarity IS NULL),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence_tag_links (
    tag_id INTEGER NOT NULL REFERENCES evidence_tags(id),
    entity_kind TEXT NOT NULL CHECK (entity_kind IN ('thread', 'comment')),
    entity_id INTEGER NOT NULL,
    PRIMARY KEY (tag_id, entity_kind, entity_id)
);

CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES research_runs(id),
    game_id INTEGER REFERENCES games(id),
    dimension TEXT NOT NULL,
    statement_zh TEXT NOT NULL,
    evidence_count INTEGER NOT NULL DEFAULT 0,
    pro_count INTEGER NOT NULL DEFAULT 0,
    con_count INTEGER NOT NULL DEFAULT 0,
    platforms_json TEXT NOT NULL DEFAULT '[]',
    languages_json TEXT NOT NULL DEFAULT '[]',
    period_start TEXT,
    period_end TEXT,
    confidence_basis TEXT NOT NULL DEFAULT '',
    ai_reasoning TEXT NOT NULL DEFAULT '',
    player_explicit INTEGER NOT NULL DEFAULT 0 CHECK (player_explicit IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_findings_run ON findings(run_id);

CREATE TABLE IF NOT EXISTS finding_evidence (
    finding_id INTEGER NOT NULL REFERENCES findings(id),
    entity_kind TEXT NOT NULL CHECK (entity_kind IN ('thread', 'comment')),
    entity_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('support', 'oppose', 'context')),
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (finding_id, entity_kind, entity_id)
);

CREATE TABLE IF NOT EXISTS sync_log (
    id INTEGER PRIMARY KEY,
    ran_at TEXT NOT NULL,
    platform_key TEXT NOT NULL REFERENCES platforms(key),
    checked INTEGER NOT NULL DEFAULT 0,
    removed INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS api_usage (
    day TEXT NOT NULL,
    resource TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, resource)
);

CREATE TABLE IF NOT EXISTS tool_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS game_metrics (
    id INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id),
    metric TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT '',
    period TEXT NOT NULL DEFAULT '',
    value TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    caveat TEXT NOT NULL DEFAULT '',
    UNIQUE (game_id, metric, language, period)
);
CREATE INDEX IF NOT EXISTS idx_metrics_game ON game_metrics(game_id, metric);

CREATE TABLE IF NOT EXISTS yt_videos (
    id INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id),
    video_id TEXT NOT NULL,
    query_term TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    channel_title TEXT NOT NULL DEFAULT '',
    published_at TEXT,
    view_count INTEGER,
    like_count INTEGER,
    comment_count INTEGER,
    captured_at TEXT NOT NULL,
    UNIQUE (game_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_yt_videos_game ON yt_videos(game_id);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    """Open (creating if needed) the owner-only evidence database."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    engine_module("private_files").prepare_private_sqlite_files(path, create=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    """Create missing tables and step old schemas forward; return the version in force.

    A v2 ``game_metrics`` table (no ``period`` column) cannot hold one row per
    month under its old uniqueness rule, so it is rebuilt: rows are copied
    with an empty period, and uniqueness moves to
    ``(game_id, metric, language, period)``.
    """
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version >= SCHEMA_VERSION:
        return version
    conn.executescript(SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(game_metrics)")}
    if columns and "period" not in columns:
        conn.execute("ALTER TABLE game_metrics RENAME TO game_metrics_v2_old")
        conn.execute(
            """
            CREATE TABLE game_metrics (
                id INTEGER PRIMARY KEY,
                game_id INTEGER NOT NULL REFERENCES games(id),
                metric TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT '',
                period TEXT NOT NULL DEFAULT '',
                value TEXT NOT NULL,
                captured_at TEXT NOT NULL,
                caveat TEXT NOT NULL DEFAULT '',
                UNIQUE (game_id, metric, language, period)
            )
            """
        )
        conn.execute(
            "INSERT INTO game_metrics (id, game_id, metric, language, period, value, "
            "captured_at, caveat) SELECT id, game_id, metric, language, '', value, "
            "captured_at, caveat FROM game_metrics_v2_old"
        )
        conn.execute("DROP TABLE game_metrics_v2_old")
    game_columns = {row[1] for row in conn.execute("PRAGMA table_info(games)")}
    if game_columns and "status" not in game_columns:
        conn.execute("ALTER TABLE games ADD COLUMN status TEXT NOT NULL DEFAULT 'adopted'")
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
    return SCHEMA_VERSION
