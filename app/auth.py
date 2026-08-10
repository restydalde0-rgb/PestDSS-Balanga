"""Authentication blueprint: login/logout, session handling, RBAC decorators.

Roles: 'admin' (full access, dataset/model/user administration) and
'user' (Agriculture Staff — full DSS access, no administration).
Sessions store user_id / username / role; the user row is re-checked on every
request so deactivating an account takes effect immediately.
"""
import functools

from flask import (Blueprint, abort, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash

from app.db import get_db, log_action

auth = Blueprint('auth', __name__)


# ------------------------------------------------------------------ helpers

def load_logged_in_user():
    """App-wide before_request: attach the current user row to g.user."""
    user_id = session.get('user_id')
    if user_id is None:
        g.user = None
        return
    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    conn.close()
    if user is None or user['status'] != 'active':
        # Account deleted or deactivated mid-session: kill the session now.
        session.clear()
        g.user = None
        return
    g.user = user


def _safe_next(target):
    """Only allow same-site relative redirect targets (no open redirects)."""
    if target and target.startswith('/') and not target.startswith('//'):
        return target
    return None


def _wants_json():
    return request.path.startswith('/api/')


def login_required(view):
    """Require a logged-in account; API paths get JSON 401, pages redirect."""
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.get('user') is None:
            if _wants_json():
                return jsonify({'status': 'error',
                                'message': 'Authentication required'}), 401
            return redirect(url_for('auth.login', next=request.path))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    """Require an active administrator account."""
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.get('user') is None:
            if _wants_json():
                return jsonify({'status': 'error',
                                'message': 'Authentication required'}), 401
            return redirect(url_for('auth.login', next=request.path))
        if g.user['role'] != 'admin':
            if _wants_json():
                return jsonify({'status': 'error',
                                'message': 'Administrator access required'}), 403
            abort(403)
        return view(*args, **kwargs)
    return wrapped


# ------------------------------------------------------------------- routes

@auth.route('/login', methods=['GET', 'POST'])
def login():
    if g.get('user') is not None:
        return redirect(url_for('main.dashboard'))

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        remember = request.form.get('remember') == 'on'

        conn = get_db()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE",
            (username,)
        ).fetchone()
        conn.close()

        if user is None or not check_password_hash(user['password_hash'], password):
            log_action('Login', target=username, status='Failed',
                       details='Invalid username or password',
                       username=username or 'anonymous')
            flash('Invalid username or password.', 'danger')
        elif user['status'] != 'active':
            log_action('Login', target=username, status='Failed',
                       details='Account inactive', username=username)
            flash('This account has been deactivated. '
                  'Please contact your administrator.', 'warning')
        else:
            # Fresh session before setting identity (session-fixation guard).
            session.clear()
            session['user_id']  = user['id']
            session['username'] = user['username']
            session['role']     = user['role']
            session.permanent   = remember
            log_action('Login', target=user['username'], username=user['username'])
            flash(f"Welcome, {user['fullname']}!", 'success')
            target = _safe_next(request.args.get('next'))
            return redirect(target or url_for('main.dashboard'))

    return render_template('login.html')


@auth.route('/logout')
def logout():
    username = session.get('username')
    if username:
        log_action('Logout', target=username)
    session.clear()
    flash('You have been signed out.', 'info')
    return redirect(url_for('auth.login'))
