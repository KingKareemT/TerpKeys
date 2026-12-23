"""Optional local browser startup using the existing Werkzeug server."""

from http.client import HTTPConnection, HTTPException
import socket
from threading import Event, Thread
from time import monotonic
import webbrowser

from werkzeug.serving import ThreadedWSGIServer


class LocalServer(ThreadedWSGIServer):
    # On Windows SO_REUSEADDR can allow a second server to bind the same port.
    # Reserve it exclusively instead of probing and then racing another launch.
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def open_when_ready(port, stopped, timeout=15):
    url = f"http://127.0.0.1:{port}/"
    deadline = monotonic() + timeout
    while not stopped.is_set() and monotonic() < deadline:
        connection = HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            connection.request("GET", "/")
            response = connection.getresponse()
            ready = response.status == 200 and b"TerpKeys" in response.read()
        except (OSError, HTTPException):
            ready = False
        finally:
            connection.close()
        if ready and not stopped.is_set():
            print(f"TerpKeys is ready: {url}", flush=True)
            try:
                if webbrowser.open(url):
                    return
            except (OSError, webbrowser.Error):
                pass
            print(f"The browser could not be opened automatically. Open {url} manually.", flush=True)
            return
        stopped.wait(0.1)
    if not stopped.is_set():
        print(f"The website did not become ready in time. Check this console; then try {url}", flush=True)


def run(app):
    app.debug = False
    try:
        server = LocalServer("127.0.0.1", 5000, app)
    except (OSError, SystemExit):
        print("Cannot start TerpKeys: local port 5000 is occupied or unavailable. "
              "If TerpKeys is already running, use its existing console and browser. "
              "Otherwise identify the program using that port before retrying. "
              "No existing process was stopped.", flush=True)
        return 1
    stopped = Event()
    browser = Thread(target=open_when_ready, args=(server.server_port, stopped), daemon=True)
    try:
        print("TerpKeys local server. Keep this console open; press Ctrl+C to stop.", flush=True)
        browser.start()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stopped.set()
        server.server_close()
        browser.join(timeout=2)
    print("TerpKeys stopped.", flush=True)
    return 0
