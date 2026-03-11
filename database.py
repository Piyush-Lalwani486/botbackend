import sqlite3, json, uuid
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).parent / "data.db"

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db():
    with get_connection() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id            TEXT PRIMARY KEY,
            created_at    TEXT NOT NULL,
            session_key   TEXT,
            topic         TEXT NOT NULL,
            mode          TEXT NOT NULL,
            exam          TEXT NOT NULL,
            creativity    INTEGER DEFAULT 2,
            response      TEXT,
            word_count    INTEGER,
            elapsed       REAL,
            sentiment     TEXT,
            emotion       TEXT,
            nlp_json      TEXT,
            tokens_matched TEXT,
            is_valid      INTEGER DEFAULT 1,
            is_flagged    INTEGER DEFAULT 0,
            flag_note     TEXT
        );

        CREATE TABLE IF NOT EXISTS flagged_tokens (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id     TEXT,
            suggested_word TEXT NOT NULL,
            category       TEXT DEFAULT 'study_concepts',
            flagged_at     TEXT NOT NULL,
            is_added       INTEGER DEFAULT 0,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        );

        CREATE TABLE IF NOT EXISTS prompt_logs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id    TEXT,
            session_key   TEXT,
            created_at    TEXT NOT NULL,
            user_message  TEXT,
            prompt_used   TEXT,
            response      TEXT,
            elapsed       REAL
        );

        CREATE TABLE IF NOT EXISTS conversations (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            conv_id       TEXT NOT NULL,
            session_key   TEXT,
            created_at    TEXT NOT NULL,
            exam          TEXT,
            user_message  TEXT,
            assistant_reply TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_sessions_created ON sessions(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_sessions_topic   ON sessions(topic);
        CREATE INDEX IF NOT EXISTS idx_sessions_mode    ON sessions(mode);
        CREATE INDEX IF NOT EXISTS idx_sessions_session ON sessions(session_key);
        CREATE INDEX IF NOT EXISTS idx_prompt_logs_date ON prompt_logs(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_conversations_conv ON conversations(conv_id);
        """)

    try:
        from auth import init_auth_tables
        init_auth_tables()
    except Exception as e:
        print(f'Auth init warning: {e}')

def save_session(topic, mode, exam, creativity, response, elapsed,
                 nlp_data, tokens_matched, session_key="") -> str:
    session_id = str(uuid.uuid4())
    sentiment  = nlp_data.get("sentiment",{}).get("label","neutral")
    emotion    = nlp_data.get("emotion",{}).get("emotion","neutral")
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO sessions
                (id,created_at,session_key,topic,mode,exam,creativity,
                 response,word_count,elapsed,sentiment,emotion,
                 nlp_json,tokens_matched,is_valid)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)
        """, (session_id, datetime.now().isoformat(), session_key,
              topic, mode, exam, creativity, response,
              len(response.split()) if response else 0,
              elapsed, sentiment, emotion,
              json.dumps(nlp_data), json.dumps(tokens_matched)))
    return session_id

def save_prompt_log(session_id, user_message, prompt_used, response, elapsed, session_key=""):
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO prompt_logs (session_id,session_key,created_at,user_message,prompt_used,response,elapsed)
            VALUES (?,?,?,?,?,?,?)
        """, (session_id, session_key, datetime.now().isoformat(),
              user_message, prompt_used, response[:2000], elapsed))

def get_prompt_logs(limit=100) -> list:
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT id,session_id,session_key,created_at,user_message,
                   prompt_used,response,elapsed
            FROM   prompt_logs
            ORDER  BY created_at DESC LIMIT ?
        """, (limit,)).fetchall()
    return [dict(r) for r in rows]

def save_conversation_turn(conv_id, session_key, user_message, assistant_reply, exam="general"):
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO conversations (conv_id,session_key,created_at,exam,user_message,assistant_reply)
            VALUES (?,?,?,?,?,?)
        """, (conv_id, session_key, datetime.now().isoformat(), exam, user_message, assistant_reply))

def get_conversations(conv_id=None, session_key=None, limit=100) -> list:
    with get_connection() as conn:
        if conv_id:
            rows = conn.execute("""
                SELECT * FROM conversations WHERE conv_id=?
                ORDER BY created_at ASC LIMIT ?
            """, (conv_id, limit)).fetchall()
        elif session_key:
            rows = conn.execute("""
                SELECT * FROM conversations WHERE session_key=?
                ORDER BY created_at DESC LIMIT ?
            """, (session_key, limit)).fetchall()
        else:
            rows = conn.execute("""
                SELECT * FROM conversations ORDER BY created_at DESC LIMIT ?
            """, (limit,)).fetchall()
    return [dict(r) for r in rows]

def cleanup_old_records(days=22) -> int:
    """Delete all records older than `days` days. Returns count of deleted rows."""
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    deleted = 0
    with get_connection() as conn:
        n = conn.execute("DELETE FROM sessions WHERE created_at < ?", (cutoff,)).rowcount
        deleted += n
        n = conn.execute("DELETE FROM prompt_logs WHERE created_at < ?", (cutoff,)).rowcount
        deleted += n
        n = conn.execute("DELETE FROM conversations WHERE created_at < ?", (cutoff,)).rowcount
        deleted += n
    return deleted

def get_history(limit=50, session_key="") -> list:
    with get_connection() as conn:
        if session_key:
            rows = conn.execute("""
                SELECT id,created_at,topic,mode,exam,sentiment,emotion,word_count,elapsed,is_flagged
                FROM sessions WHERE session_key=? ORDER BY created_at DESC LIMIT ?
            """, (session_key, limit)).fetchall()
        else:
            rows = conn.execute("""
                SELECT id,created_at,topic,mode,exam,sentiment,emotion,word_count,elapsed,is_flagged
                FROM sessions ORDER BY created_at DESC LIMIT ?
            """, (limit,)).fetchall()
    return [dict(r) for r in rows]

def get_session_detail(session_id) -> dict:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not row: return None
    d = dict(row)
    d["nlp_data"]      = json.loads(d.get("nlp_json","{}"))
    d["tokens_matched"] = json.loads(d.get("tokens_matched","[]"))
    return d

def search_history(query, limit=5) -> list:
    words = [w for w in query.lower().split() if len(w)>3][:5]
    if not words: return []
    conds  = " OR ".join(["LOWER(topic) LIKE ?" for _ in words])
    params = [f"%{w}%" for w in words] + [limit]
    with get_connection() as conn:
        rows = conn.execute(f"""
            SELECT id,created_at,topic,mode,exam,word_count
            FROM sessions WHERE ({conds}) AND response IS NOT NULL
            ORDER BY created_at DESC LIMIT ?
        """, params).fetchall()
    return [dict(r) for r in rows]

def flag_session(session_id, note="") -> bool:
    with get_connection() as conn:
        n = conn.execute("UPDATE sessions SET is_flagged=1, flag_note=? WHERE id=?",
                         (note, session_id)).rowcount
    return n > 0

def unflag_session(session_id) -> bool:
    with get_connection() as conn:
        n = conn.execute("UPDATE sessions SET is_flagged=0, flag_note=NULL WHERE id=?",
                         (session_id,)).rowcount
    return n > 0

def add_flagged_token(session_id, word, category="study_concepts"):
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO flagged_tokens (session_id,suggested_word,category,flagged_at)
            VALUES (?,?,?,?)
        """, (session_id, word.lower(), category, datetime.now().isoformat()))

def get_flagged_sessions(limit=100) -> list:
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT id,created_at,topic,mode,exam,flag_note,sentiment,emotion,word_count
            FROM sessions WHERE is_flagged=1 ORDER BY created_at DESC LIMIT ?
        """, (limit,)).fetchall()
    return [dict(r) for r in rows]

def get_admin_stats() -> dict:
    with get_connection() as conn:
        total   = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        flagged = conn.execute("SELECT COUNT(*) FROM sessions WHERE is_flagged=1").fetchone()[0]
        by_mode = conn.execute("SELECT mode, COUNT(*) as cnt FROM sessions GROUP BY mode ORDER BY cnt DESC").fetchall()
        by_exam = conn.execute("SELECT exam, COUNT(*) as cnt FROM sessions GROUP BY exam ORDER BY cnt DESC").fetchall()
        top_topics = conn.execute("SELECT topic, COUNT(*) as cnt FROM sessions GROUP BY LOWER(topic) ORDER BY cnt DESC LIMIT 10").fetchall()
        prompt_count = conn.execute("SELECT COUNT(*) FROM prompt_logs").fetchone()[0]
        conv_count   = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        avg_elapsed  = conn.execute("SELECT ROUND(AVG(elapsed),2) FROM sessions WHERE elapsed IS NOT NULL").fetchone()[0]
        today = datetime.now().date().isoformat()
        today_q = conn.execute("SELECT COUNT(*) FROM sessions WHERE created_at LIKE ?", (f"{today}%",)).fetchone()[0]
    return {
        "total_queries":  total,
        "today_queries":  today_q,
        "flagged_count":  flagged,
        "prompt_logs":    prompt_count,
        "conversations":  conv_count,
        "avg_elapsed":    avg_elapsed,
        "by_mode":        [dict(r) for r in by_mode],
        "by_exam":        [dict(r) for r in by_exam],
        "top_topics":     [dict(r) for r in top_topics],
    }
