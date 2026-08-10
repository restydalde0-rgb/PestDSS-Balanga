"""Shared database helpers for the Pest DSS.

Kept intentionally tiny: a connection factory and the audit-log writer.
Lives in its own module so app.auth / app.admin / app.routes can all import
it without circular imports.
"""
import os
import sqlite3

from flask import session

_BASE_DIR = os.path.dirname(os.path.dirname(__file__))

# The live database is <repo>/predictions.db. PESTDSS_DB_PATH redirects every
# connection in the process to somewhere else; it exists so the automated test
# suite can run against a throw-away database instead of the real one. It is
# read ONCE at import time on purpose: several modules do `from app.db import
# DB_PATH` (a value binding, not an attribute lookup), so the redirection has
# to be in place before the first import — which an environment variable
# achieves and an app.config key cannot. Unset in normal operation.
DB_PATH   = os.environ.get('PESTDSS_DB_PATH') or os.path.join(_BASE_DIR, 'predictions.db')


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def log_action(action, target='', status='Success', details='', username=None):
    """Record an administrator/user action in the audit_log table.

    Auditing must never break the action being audited, so failures here are
    swallowed after best effort.
    """
    if username is None:
        try:
            username = session.get('username') or 'anonymous'
        except RuntimeError:  # outside a request context (background jobs)
            username = 'system'
    try:
        conn = get_db()
        conn.execute(
            "INSERT INTO audit_log (username, action, target, status, details) "
            "VALUES (?, ?, ?, ?, ?)",
            (username, action, target, status, details)
        )
        conn.commit()
        conn.close()
    except sqlite3.Error:
        pass
