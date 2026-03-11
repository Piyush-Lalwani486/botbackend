import sqlite3, json, hashlib, uuid, secrets
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).parent / "data.db"

ALL_PERMISSIONS = {
    'payments.view':      'View fee payment records',
    'payments.edit':      'Edit and update payment records',
    'attendance.view':    'View student attendance',
    'attendance.edit':    'Mark and edit attendance',
    'scores.view':        'View student test scores',
    'scores.edit':        'Enter and edit test scores',
    'students.view':      'View student profiles',
    'students.edit':      'Add / edit student details',
    'staff.view':         'View staff information',
    'staff.edit':         'Add / edit staff details',
    'expenses.view':      'View expense records',
    'expenses.edit':      'Add / edit expense entries',
    'reports.view':       'View institute reports and analytics',
    'csv.manage':         'Upload, replace, and delete CSV data files',
    'csv.upload':         'Upload data CSV files',
    'csv.clean':          'Run auto-clean on CSV files',
    'ai_chat.use':        'Use the AI tutor chat',
    'prompts.view':       'View AI prompt history',
    'prompts.manage':     'Save, edit, and delete saved prompts',
    'tokens.edit':        'Add / edit NLP tokens',
    'users.view':         'View all system users',
    'users.manage':       'Create, edit, and deactivate users',
    'roles.manage':       'Create and manage custom roles',
    'fee_alerts.manage':  'Configure and send fee due notifications',
}

PERMISSION_GROUPS = [
    {'group': 'Payments & Finance', 'icon': '💰',
     'perms': ['payments.view', 'payments.edit', 'expenses.view', 'expenses.edit', 'reports.view']},
    {'group': 'Students', 'icon': '👥',
     'perms': ['students.view', 'students.edit', 'scores.view', 'scores.edit',
               'attendance.view', 'attendance.edit']},
    {'group': 'Staff', 'icon': '👩‍🏫', 'perms': ['staff.view', 'staff.edit']},
    {'group': 'Data & CSV', 'icon': '📂', 'perms': ['csv.upload', 'csv.clean', 'csv.manage']},
    {'group': 'AI & System', 'icon': '🤖',
     'perms': ['ai_chat.use', 'prompts.view', 'prompts.manage', 'tokens.edit', 'fee_alerts.manage']},
    {'group': 'User Management', 'icon': '🔐',
     'perms': ['users.view', 'users.manage', 'roles.manage']},
]

BUILT_IN_ROLES = {
    'super_admin': {
        'label': 'Super Admin',
        'description': 'Full access to everything. Can change any credentials.',
        'permissions': list(ALL_PERMISSIONS.keys()),
        'color': '#7C3AED',
    },
    'admin': {
        'label': 'Admin',
        'description': 'Full access except changing Super Admin credentials.',
        'permissions': list(ALL_PERMISSIONS.keys()),
        'color': '#1B2B4B',
    },
    'teacher': {
        'label': 'Teacher / Faculty',
        'description': 'View students and scores, mark attendance, use AI Tutor.',
        'permissions': ['students.view', 'scores.view', 'scores.edit',
                        'attendance.view', 'attendance.edit', 'ai_chat.use', 'reports.view'],
        'color': '#059669',
    },
    'payments_manager': {
        'label': 'Payments Manager',
        'description': 'Manage fee payment records and send fee alerts.',
        'permissions': ['payments.view', 'payments.edit', 'expenses.view', 'reports.view',
                        'students.view', 'csv.upload', 'ai_chat.use', 'fee_alerts.manage'],
        'color': '#0EA5E9',
    },
    'attendance_manager': {
        'label': 'Attendance Manager',
        'description': 'View and mark student attendance.',
        'permissions': ['attendance.view', 'attendance.edit', 'students.view', 'csv.upload', 'ai_chat.use'],
        'color': '#2563EB',
    },
    'counsellor': {
        'label': 'Academic Counsellor',
        'description': 'View student scores and attendance. Use AI recommendations.',
        'permissions': ['students.view', 'scores.view', 'attendance.view', 'ai_chat.use'],
        'color': '#8B5CF6',
    },
    'receptionist': {
        'label': 'Receptionist',
        'description': 'Look up student details and fee status.',
        'permissions': ['students.view', 'payments.view'],
        'color': '#D97706',
    },
    'expense_manager': {
        'label': 'Expense Manager',
        'description': 'Full access to expenses, payroll, and financial records.',
        'permissions': ['expenses.view', 'expenses.edit', 'payments.view', 'reports.view', 'staff.view'],
        'color': '#F59E0B',
    },
    'csv_manager': {
        'label': 'Data Manager',
        'description': 'Upload, replace, and manage all CSV data files.',
        'permissions': ['csv.upload', 'csv.clean', 'csv.manage', 'reports.view'],
        'color': '#6366F1',
    },
    'viewer': {
        'label': 'Viewer (Read Only)',
        'description': 'Can only view data — no editing allowed.',
        'permissions': ['payments.view', 'students.view', 'scores.view',
                        'attendance.view', 'staff.view', 'expenses.view', 'reports.view'],
        'color': '#6B7280',
    },
}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _hash_password(password: str) -> str:
    return hashlib.sha256(f"flipflop_salt_v1{password}".encode()).hexdigest()


def _log(conn, user_id, user_email, action, detail, ip):
    conn.execute(
        "INSERT INTO auth_log (user_id,user_email,action,detail,ip,created_at) VALUES (?,?,?,?,?,?)",
        (user_id, user_email, action, detail, ip, datetime.now().isoformat())
    )


def init_auth_tables():
    with get_db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS roles (
            id          TEXT PRIMARY KEY,
            name        TEXT UNIQUE NOT NULL,
            label       TEXT NOT NULL,
            description TEXT,
            permissions TEXT NOT NULL,
            color       TEXT DEFAULT '#475569',
            is_system   INTEGER DEFAULT 0,
            created_by  TEXT,
            created_at  TEXT NOT NULL,
            updated_at  TEXT
        );
        CREATE TABLE IF NOT EXISTS users (
            id             TEXT PRIMARY KEY,
            name           TEXT NOT NULL,
            email          TEXT UNIQUE NOT NULL,
            password_hash  TEXT NOT NULL,
            role_id        TEXT NOT NULL,
            is_active      INTEGER DEFAULT 1,
            is_super_admin INTEGER DEFAULT 0,
            created_by     TEXT,
            created_at     TEXT NOT NULL,
            last_login     TEXT,
            login_count    INTEGER DEFAULT 0,
            notes          TEXT,
            updated_at     TEXT,
            FOREIGN KEY (role_id) REFERENCES roles(id)
        );
        CREATE TABLE IF NOT EXISTS auth_tokens (
            token       TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL,
            created_at  TEXT NOT NULL,
            expires_at  TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS auth_log (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id    TEXT,
            user_email TEXT,
            action     TEXT NOT NULL,
            detail     TEXT,
            ip         TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_users_email   ON users(email);
        CREATE INDEX IF NOT EXISTS idx_tokens_token  ON auth_tokens(token);
        CREATE INDEX IF NOT EXISTS idx_auth_log_user ON auth_log(user_id);
        """)
    _seed_roles_and_super_admin()


def _seed_roles_and_super_admin():
    with get_db() as conn:
        for role_name, role_data in BUILT_IN_ROLES.items():
            if not conn.execute("SELECT id FROM roles WHERE name=?", (role_name,)).fetchone():
                conn.execute(
                    "INSERT INTO roles (id,name,label,description,permissions,color,is_system,created_at) VALUES (?,?,?,?,?,?,1,?)",
                    (str(uuid.uuid4()), role_name, role_data['label'], role_data['description'],
                     json.dumps(role_data['permissions']), role_data['color'], datetime.now().isoformat())
                )

        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            sa   = conn.execute("SELECT id FROM roles WHERE name='super_admin'").fetchone()
            adm  = conn.execute("SELECT id FROM roles WHERE name='admin'").fetchone()
            now  = datetime.now().isoformat()
            if sa:
                conn.execute(
                    "INSERT INTO users (id,name,email,password_hash,role_id,is_super_admin,created_at) VALUES (?,?,?,?,?,1,?)",
                    (str(uuid.uuid4()), 'Saloni Nebhnani', 'saloni@flipflop.edu',
                     _hash_password('ffdl2026'), sa['id'], now)
                )
            if adm:
                conn.execute(
                    "INSERT INTO users (id,name,email,password_hash,role_id,is_super_admin,created_at,notes) VALUES (?,?,?,?,?,0,?,?)",
                    (str(uuid.uuid4()), 'Piyush Lalwani', 'piyushlalwani486@gmail.com',
                     _hash_password('1122334455'), adm['id'], now, 'Admin account')
                )


def login_user(email: str, password: str, ip: str = '') -> dict:
    with get_db() as conn:
        user = conn.execute("""
            SELECT u.*, r.name as role_name, r.label as role_label,
                   r.permissions, r.color as role_color
            FROM users u JOIN roles r ON u.role_id = r.id
            WHERE u.email = ? AND u.is_active = 1
        """, (email.strip().lower(),)).fetchone()

        if not user:
            _log(conn, None, email, 'login_failed', 'User not found', ip)
            return {'error': 'Invalid email or password'}

        if user['password_hash'] != _hash_password(password):
            _log(conn, user['id'], email, 'login_failed', 'Wrong password', ip)
            return {'error': 'Invalid email or password'}

        token = secrets.token_hex(32)
        expires = (datetime.now() + timedelta(days=7)).isoformat()
        conn.execute(
            "INSERT INTO auth_tokens (token,user_id,created_at,expires_at) VALUES (?,?,?,?)",
            (token, user['id'], datetime.now().isoformat(), expires)
        )
        conn.execute(
            "UPDATE users SET last_login=?, login_count=login_count+1 WHERE id=?",
            (datetime.now().isoformat(), user['id'])
        )
        _log(conn, user['id'], email, 'login_success', '', ip)

        return {
            'token':          token,
            'user_id':        user['id'],
            'name':           user['name'],
            'email':          user['email'],
            'role_name':      user['role_name'],
            'role_label':     user['role_label'],
            'role_color':     user['role_color'],
            'permissions':    json.loads(user['permissions'] or '[]'),
            'is_super_admin': bool(user['is_super_admin']),
        }


def verify_token(token: str) -> dict:
    if not token:
        return {}
    with get_db() as conn:
        row = conn.execute("""
            SELECT at.user_id, at.expires_at,
                   u.name, u.email, u.is_super_admin, u.is_active,
                   r.name as role_name, r.label as role_label,
                   r.permissions, r.color as role_color, r.id as role_id
            FROM auth_tokens at
            JOIN users u ON at.user_id = u.id
            JOIN roles r ON u.role_id  = r.id
            WHERE at.token = ?
        """, (token,)).fetchone()

        if not row or not row['is_active']:
            return {}
        if datetime.fromisoformat(row['expires_at']) < datetime.now():
            conn.execute("DELETE FROM auth_tokens WHERE token=?", (token,))
            return {}

        return {
            'user_id':        row['user_id'],
            'name':           row['name'],
            'email':          row['email'],
            'role_name':      row['role_name'],
            'role_label':     row['role_label'],
            'role_color':     row['role_color'],
            'permissions':    json.loads(row['permissions'] or '[]'),
            'is_super_admin': bool(row['is_super_admin']),
        }


def logout_user(token: str) -> dict:
    with get_db() as conn:
        user = verify_token(token)
        conn.execute("DELETE FROM auth_tokens WHERE token=?", (token,))
        if user:
            _log(conn, user.get('user_id'), user.get('email'), 'logout', '', '')
    return {'ok': True}


def create_user(name: str, email: str, password: str, role_name: str,
                notes: str = '', created_by: str = '') -> dict:
    with get_db() as conn:
        existing = conn.execute("SELECT id, is_active FROM users WHERE email=?",
                                (email.strip().lower(),)).fetchone()
        if existing:
            if existing['is_active']:
                return {'error': f'Email {email} is already in use'}
            return {'error': f'Email {email} belongs to a deactivated account'}

        role = conn.execute("SELECT id FROM roles WHERE name=?", (role_name,)).fetchone()
        if not role:
            return {'error': f'Role "{role_name}" not found'}

        uid = str(uuid.uuid4())
        is_sa = 1 if role_name == 'super_admin' else 0
        conn.execute(
            "INSERT INTO users (id,name,email,password_hash,role_id,is_super_admin,created_by,created_at,notes) VALUES (?,?,?,?,?,?,?,?,?)",
            (uid, name.strip(), email.strip().lower(), _hash_password(password),
             role['id'], is_sa, created_by, datetime.now().isoformat(), notes)
        )
        _log(conn, created_by, email, 'user_created', f'{name} as {role_name}', '')
        return {'ok': True, 'user_id': uid}


def update_user(user_id: str, updates: dict, by_token: str) -> dict:
    with get_db() as conn:
        target = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not target:
            return {'error': 'User not found'}

        if target['is_super_admin'] and updates.get('role_name') not in (None, 'super_admin'):
            sa_count = conn.execute(
                "SELECT COUNT(*) FROM users WHERE is_super_admin=1 AND is_active=1"
            ).fetchone()[0]
            if sa_count <= 1:
                return {'error': 'Cannot remove the only Super Admin'}

        if 'role_name' in updates:
            role = conn.execute("SELECT id FROM roles WHERE name=?", (updates['role_name'],)).fetchone()
            if not role:
                return {'error': f'Role "{updates["role_name"]}" not found'}
            conn.execute(
                "UPDATE users SET role_id=?, is_super_admin=?, updated_at=? WHERE id=?",
                (role['id'], 1 if updates['role_name'] == 'super_admin' else 0,
                 datetime.now().isoformat(), user_id)
            )

        if 'name' in updates:
            conn.execute("UPDATE users SET name=? WHERE id=?", (updates['name'], user_id))

        if 'email' in updates and updates['email']:
            new_email = updates['email'].strip().lower()
            if conn.execute("SELECT id FROM users WHERE email=? AND id!=?",
                            (new_email, user_id)).fetchone():
                return {'error': f'Email {new_email} is already used by another account'}
            conn.execute("UPDATE users SET email=? WHERE id=?", (new_email, user_id))

        if 'is_active' in updates:
            conn.execute("UPDATE users SET is_active=? WHERE id=?",
                         (int(updates['is_active']), user_id))

        if 'notes' in updates:
            conn.execute("UPDATE users SET notes=? WHERE id=?", (updates['notes'], user_id))

        if 'password' in updates and updates['password']:
            conn.execute("UPDATE users SET password_hash=? WHERE id=?",
                         (_hash_password(updates['password']), user_id))

        _log(conn, by_token, target['email'], 'user_updated', str(list(updates.keys())), '')
        return {'ok': True}


def delete_user(user_id: str, by_token: str) -> dict:
    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            return {'error': 'User not found'}
        if user['is_super_admin']:
            sa_count = conn.execute(
                "SELECT COUNT(*) FROM users WHERE is_super_admin=1 AND is_active=1"
            ).fetchone()[0]
            if sa_count <= 1:
                return {'error': 'Cannot delete the only Super Admin'}
        conn.execute("UPDATE users SET is_active=0, updated_at=? WHERE id=?",
                     (datetime.now().isoformat(), user_id))
        conn.execute("DELETE FROM auth_tokens WHERE user_id=?", (user_id,))
        _log(conn, by_token, user['email'], 'user_deleted', '', '')
        return {'ok': True}


def list_users() -> list:
    with get_db() as conn:
        rows = conn.execute("""
            SELECT u.id, u.name, u.email, u.is_active, u.is_super_admin,
                   u.created_at, u.last_login, u.login_count, u.notes,
                   r.name as role_name, r.label as role_label, r.color as role_color
            FROM users u JOIN roles r ON u.role_id=r.id
            ORDER BY u.created_at DESC
        """).fetchall()
    return [dict(r) for r in rows]


def create_role(name: str, label: str, description: str,
                permissions: list, color: str, by_token: str) -> dict:
    name_clean = name.strip().lower().replace(' ', '_')
    if name_clean in BUILT_IN_ROLES:
        return {'error': 'Cannot override a built-in role name'}

    with get_db() as conn:
        if conn.execute("SELECT id FROM roles WHERE name=?", (name_clean,)).fetchone():
            return {'error': f'Role "{name_clean}" already exists'}

        invalid = [p for p in permissions if p not in ALL_PERMISSIONS]
        if invalid:
            return {'error': f'Invalid permissions: {", ".join(invalid)}'}

        role_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO roles (id,name,label,description,permissions,color,is_system,created_by,created_at) VALUES (?,?,?,?,?,?,0,?,?)",
            (role_id, name_clean, label, description,
             json.dumps(permissions), color, by_token, datetime.now().isoformat())
        )
        _log(conn, by_token, '', 'role_created', f'{label} ({name_clean})', '')
        return {'ok': True, 'role_id': role_id}


def update_role(role_id: str, updates: dict, by_token: str) -> dict:
    with get_db() as conn:
        role = conn.execute("SELECT * FROM roles WHERE id=?", (role_id,)).fetchone()
        if not role:
            return {'error': 'Role not found'}
        if role['is_system']:
            return {'error': 'Cannot edit a built-in system role'}

        if 'permissions' in updates:
            invalid = [p for p in updates['permissions'] if p not in ALL_PERMISSIONS]
            if invalid:
                return {'error': f'Invalid permissions: {", ".join(invalid)}'}
            conn.execute("UPDATE roles SET permissions=?, updated_at=? WHERE id=?",
                         (json.dumps(updates['permissions']), datetime.now().isoformat(), role_id))

        for field in ['label', 'description', 'color']:
            if field in updates:
                conn.execute(f"UPDATE roles SET {field}=? WHERE id=?", (updates[field], role_id))

        _log(conn, by_token, '', 'role_updated', role['name'], '')
        return {'ok': True}


def delete_role(role_id: str, by_token: str) -> dict:
    with get_db() as conn:
        role = conn.execute("SELECT * FROM roles WHERE id=?", (role_id,)).fetchone()
        if not role:
            return {'error': 'Role not found'}
        if role['is_system']:
            return {'error': 'Cannot delete a built-in system role'}
        users_with_role = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role_id=?", (role_id,)
        ).fetchone()[0]
        if users_with_role > 0:
            return {'error': f'Cannot delete role — {users_with_role} user(s) assigned to it'}
        conn.execute("DELETE FROM roles WHERE id=?", (role_id,))
        _log(conn, by_token, '', 'role_deleted', role['name'], '')
        return {'ok': True}


def list_roles() -> list:
    with get_db() as conn:
        rows = conn.execute("""
            SELECT r.*, COUNT(u.id) as user_count
            FROM roles r
            LEFT JOIN users u ON u.role_id=r.id AND u.is_active=1
            GROUP BY r.id
            ORDER BY r.is_system DESC, r.created_at ASC
        """).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d['permissions'] = json.loads(d.get('permissions', '[]'))
        result.append(d)
    return result


def get_auth_log(limit=100) -> list:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM auth_log ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_all_permissions() -> dict:
    return ALL_PERMISSIONS


def get_permission_groups() -> list:
    return PERMISSION_GROUPS
