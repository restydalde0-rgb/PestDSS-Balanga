"""
wsgi.py
-------
Flask application entry point.
Run: python wsgi.py

Set FLASK_DEBUG=0 to disable the Werkzeug debugger/reloader (recommended for
any deployment reachable by other machines — debug mode allows remote code
execution through the interactive debugger).
"""

import os

from app import create_app

app = create_app()

if __name__ == '__main__':
    debug = os.environ.get('FLASK_DEBUG', '1') == '1'
    app.run(debug=debug, host='0.0.0.0', port=5000)
