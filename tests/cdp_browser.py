"""Minimal headless-Chrome driver over the DevTools protocol — stdlib only.

Exists so the collapse-persistence regression can be tested in a REAL browser
(sessionStorage, Bootstrap's collapse events, a real reload) without adding
Playwright or Selenium to the project. Deliberately small: launch a locally
installed Chrome/Edge headless, open one page target, send CDP commands over a
hand-rolled WebSocket client, and evaluate JavaScript.

Not a test module (no ``test_`` prefix); imported by
test_ui_collapse_no_persist_browser.py, which SKIPS when no browser is
installed or the browser cannot be started.
"""
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request

_CANDIDATES = [
    os.environ.get('PESTDSS_TEST_BROWSER') or '',
    r'C:\Program Files\Google\Chrome\Application\chrome.exe',
    r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
    r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
    r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
]
_ON_PATH = ('google-chrome', 'google-chrome-stable', 'chromium',
            'chromium-browser', 'chrome', 'msedge')


class BrowserUnavailable(Exception):
    """The environment cannot run a headless browser (a skip, not a failure)."""


def find_browser():
    for path in _CANDIDATES:
        if path and os.path.isfile(path):
            return path
    for name in _ON_PATH:
        found = shutil.which(name)
        if found:
            return found
    return None


class _WebSocket:
    """Just enough RFC 6455 for CDP: masked client text frames, unmasked
    server frames, continuation frames, ping/pong."""

    def __init__(self, url, timeout=30):
        assert url.startswith('ws://'), url
        hostport, _, path = url[len('ws://'):].partition('/')
        host, _, port = hostport.partition(':')
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            'GET /%s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n'
            'Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n'
            'Sec-WebSocket-Version: 13\r\n\r\n' % (path, hostport, key)).encode())
        head = b''
        while b'\r\n\r\n' not in head:
            chunk = self.sock.recv(1024)
            if not chunk:
                raise BrowserUnavailable('DevTools closed during handshake')
            head += chunk
        if b' 101 ' not in head.split(b'\r\n', 1)[0]:
            raise BrowserUnavailable('DevTools refused the WebSocket: %r' % head[:200])
        self._buf = head.split(b'\r\n\r\n', 1)[1]

    def _read(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError('DevTools socket closed')
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send_frame(self, opcode, payload):
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack('!H', n)
        else:
            header += bytes([0x80 | 127]) + struct.pack('!Q', n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def send(self, text):
        self._send_frame(0x1, text.encode('utf-8'))

    def recv(self):
        message = b''
        while True:
            b1, b2 = self._read(2)
            fin, opcode = b1 & 0x80, b1 & 0x0F
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack('!H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('!Q', self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 0x9:                       # ping
                self._send_frame(0xA, data)
                continue
            if opcode == 0x8:                       # close
                raise ConnectionError('DevTools closed the WebSocket')
            if opcode in (0x0, 0x1, 0x2):
                message += data
                if fin:
                    return message.decode('utf-8')

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class Browser:
    """One headless browser process with one page target."""

    def __init__(self, executable, start_timeout=30):
        self.profile = tempfile.mkdtemp(prefix='pestdss_cdp_')
        self.proc = subprocess.Popen(
            [executable, '--headless=new', '--remote-debugging-port=0',
             '--user-data-dir=' + self.profile, '--no-first-run',
             '--no-default-browser-check', '--disable-extensions',
             '--disable-gpu', '--window-size=1400,1000', 'about:blank'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.ws = None
        self._id = 0
        try:
            port = self._wait_for_port(start_timeout)
            # Generous: a command issued while the server renders a heavy page
            # must not trip the socket timeout.
            self.ws = _WebSocket(self._page_ws_url(port, start_timeout), timeout=120)
            self.call('Page.enable')
            self.call('Runtime.enable')
        except BaseException:
            self.close()
            raise

    def _wait_for_port(self, timeout):
        marker = os.path.join(self.profile, 'DevToolsActivePort')
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise BrowserUnavailable('browser exited with code %s' % self.proc.returncode)
            try:
                with open(marker, encoding='utf-8') as f:
                    first = f.readline().strip()
                if first:
                    return int(first)
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
        raise BrowserUnavailable('browser did not open a DevTools port')

    def _page_ws_url(self, port, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with urllib.request.urlopen('http://127.0.0.1:%d/json/list' % port,
                                            timeout=5) as r:
                    targets = json.loads(r.read().decode('utf-8'))
                for t in targets:
                    if t.get('type') == 'page' and t.get('webSocketDebuggerUrl'):
                        return t['webSocketDebuggerUrl']
            except OSError:
                pass
            time.sleep(0.2)
        raise BrowserUnavailable('no page target exposed by the browser')

    def call(self, method, **params):
        self._id += 1
        my_id = self._id
        self.ws.send(json.dumps({'id': my_id, 'method': method, 'params': params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get('id') == my_id:
                if 'error' in msg:
                    raise RuntimeError('%s failed: %s' % (method, msg['error']))
                return msg.get('result', {})

    def js(self, expression):
        """Evaluate in the page and return the JSON value (promises awaited)."""
        res = self.call('Runtime.evaluate', expression=expression,
                        returnByValue=True, awaitPromise=True)
        if res.get('exceptionDetails'):
            raise RuntimeError('JS error in %r: %s' % (
                expression[:120], res['exceptionDetails'].get('exception', {})
                .get('description') or res['exceptionDetails'].get('text')))
        return res.get('result', {}).get('value')

    def wait_for(self, expression, timeout=20, interval=0.1):
        """Poll a JS expression until it is truthy; return it, or None on timeout."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                value = self.js(expression)
            except RuntimeError:
                value = None                 # page mid-navigation
            if value:
                return value
            time.sleep(interval)
        return None

    def goto(self, url, timeout=30):
        self.call('Page.navigate', url=url)
        time.sleep(0.2)
        return self.wait_for("document.readyState === 'complete' && location.href", timeout)

    def reload(self, timeout=30):
        self.call('Page.reload', ignoreCache=False)
        time.sleep(0.3)
        return self.wait_for("document.readyState === 'complete'", timeout)

    def close(self):
        if self.ws:
            self.ws.close()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        for _ in range(10):                  # Windows holds profile files briefly
            shutil.rmtree(self.profile, ignore_errors=True)
            if not os.path.exists(self.profile):
                break
            time.sleep(0.3)
