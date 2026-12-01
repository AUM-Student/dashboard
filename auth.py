"""Local prototype credentials and server-side role enforcement."""
from contextlib import closing
from hashlib import pbkdf2_hmac
from hmac import compare_digest
import re
import secrets
import sqlite3
import time

ROLES = ('Manager', 'Analyst', 'Administrator')
ITERATIONS = 600_000
MAX_FAILURES = 5
LOCK_SECONDS = 300


def password_record(password):
    if not 12 <= len(password) <= 128:
        raise ValueError('Use a password with 12–128 characters.')
    salt = secrets.token_bytes(16)
    return salt, password_digest(password, salt)


def password_digest(password, salt):
    return pbkdf2_hmac('sha256', password.encode(), salt, ITERATIONS)


def email_key(email):
    return email.strip().lower()


def checked_email(email):
    email = email_key(email)
    if len(email) > 254 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
        raise ValueError('Enter a valid email address.')
    return email


class AccountStore:
    def __init__(self, path):
        self.path = path

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def initialize(self, admin_email=None, admin_password=None):
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    email TEXT PRIMARY KEY, role TEXT NOT NULL, active INTEGER NOT NULL,
                    salt BLOB NOT NULL, digest BLOB NOT NULL, revision TEXT NOT NULL,
                    failures INTEGER NOT NULL DEFAULT 0, locked_until INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS activity (
                    id INTEGER PRIMARY KEY, time_utc TEXT DEFAULT CURRENT_TIMESTAMP,
                    actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL
                );
            """)
            if admin_email and admin_password:
                db.execute('BEGIN IMMEDIATE')
                if not db.execute('SELECT 1 FROM accounts LIMIT 1').fetchone():
                    self._insert(db, checked_email(admin_email), 'Administrator', admin_password)

    @staticmethod
    def _insert(db, email, role, password):
        if role not in ROLES:
            raise ValueError('Choose a valid role.')
        salt, digest = password_record(password)
        db.execute('INSERT INTO accounts(email,role,active,salt,digest,revision) VALUES(?,?,1,?,?,?)',
                   (email, role, salt, digest, secrets.token_hex(16)))

    def authenticate(self, email, password):
        if len(password) > 128 or len(email) > 254:
            return None
        email = email_key(email)
        now = int(time.time())
        with closing(self.connect()) as db, db:
            account = db.execute('SELECT * FROM accounts WHERE email=?', (email,)).fetchone()
            digest = password_digest(password, account['salt'] if account else bytes(16))
            if not account or not account['active'] or account['locked_until'] > now:
                return None
            if compare_digest(digest, account['digest']):
                result = db.execute('UPDATE accounts SET failures=0,locked_until=0 '
                                    'WHERE email=? AND revision=? AND active=1 AND locked_until<=?',
                                    (email, account['revision'], now))
                return (email, account['revision']) if result.rowcount else None
            db.execute(
                'UPDATE accounts SET failures=CASE WHEN failures>=? THEN 0 ELSE failures+1 END, '
                'locked_until=CASE WHEN failures>=? THEN ? ELSE 0 END '
                'WHERE email=? AND revision=? AND locked_until<=?',
                (MAX_FAILURES-1, MAX_FAILURES-1, now+LOCK_SECONDS, email, account['revision'], now),
            )
            return None

    @staticmethod
    def _identity(db, identity):
        if identity is None:
            return None
        return db.execute('SELECT email,role FROM accounts WHERE email=? AND revision=? AND active=1',
                          identity).fetchone()

    def identity(self, identity):
        with closing(self.connect()) as db:
            account = self._identity(db, identity)
            return dict(account) if account else None

    @classmethod
    def _admin(cls, db, identity):
        actor = cls._identity(db, identity)
        if not actor or actor['role'] != 'Administrator':
            raise PermissionError('Administrator access is required.')
        return actor['email']

    def accounts(self, identity):
        with closing(self.connect()) as db:
            self._admin(db, identity)
            return [dict(row) for row in db.execute(
                'SELECT email, role, active FROM accounts ORDER BY email')]

    def activity(self, identity):
        with closing(self.connect()) as db:
            self._admin(db, identity)
            return [dict(row) for row in db.execute(
                'SELECT time_utc,actor,action,target FROM activity ORDER BY id DESC LIMIT 25')]

    def create_account(self, identity, email, role, password):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            actor = self._admin(db, identity)
            email = checked_email(email)
            try:
                self._insert(db, email, role, password)
            except sqlite3.IntegrityError as error:
                raise ValueError('An account already uses that email.') from error
            db.execute('INSERT INTO activity(actor,action,target) VALUES(?,?,?)',
                       (actor, 'Created account', email))

    def update_account(self, identity, email, role, active, password=None):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            actor = self._admin(db, identity)
            if email == actor:
                raise ValueError('Ask another administrator to change this account.')
            if role not in ROLES:
                raise ValueError('Choose a valid role.')
            old = db.execute('SELECT salt,digest FROM accounts WHERE email=?', (email,)).fetchone()
            if not old:
                raise ValueError('Account is unavailable.')
            salt, digest = password_record(password) if password else (old['salt'], old['digest'])
            db.execute('UPDATE accounts SET role=?,active=?,salt=?,digest=?,revision=?,failures=0,locked_until=0 '
                       'WHERE email=?', (role, bool(active), salt, digest, secrets.token_hex(16), email))
            action = 'Updated account and password' if password else 'Updated account'
            db.execute('INSERT INTO activity(actor,action,target) VALUES(?,?,?)', (actor, action, email))
