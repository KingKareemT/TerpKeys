"""Run with PYTHONPATH=src and an installed Chromium executable as argv[1]."""
from pathlib import Path
import re
import subprocess
import sys
from time import perf_counter
from tempfile import TemporaryDirectory
from threading import Thread

from werkzeug.serving import make_server
from terpkeys.app import create_app
from terpkeys.database.migrations import initialize
from terpkeys.database.seed import seed_database


def main(browser):
    started = perf_counter()
    here = Path(__file__).resolve().parent
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        db = directory / "fixtures.sqlite3"
        initialize(db)
        seed_database(db, here.parent / "legacy/terminal/apartments.txt")
        app = create_app({"DATABASE": db, "DEMO_MODE": True})

        @app.get("/check")
        def check():
            return (here / "browser_compare.html").read_text(encoding="utf-8")

        with make_server("127.0.0.1", 0, app, threaded=True) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                run = subprocess.run([
                    browser, "--headless", "--disable-gpu", "--disable-background-networking",
                    "--force-prefers-reduced-motion", "--no-first-run", "--disable-sync", "--no-proxy-server",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                    f"--user-data-dir={directory / 'profile'}", "--dump-dom",
                    "--virtual-time-budget=25000", f"http://127.0.0.1:{server.server_port}/check"
                ], capture_output=True, timeout=60)
                result = re.search(rb'<pre id="out">([^<]*)</pre>', run.stdout)
                report = result[1].decode() if result else "Browser returned no test report"
                print(report)
                print(f"Browser elapsed {perf_counter() - started:.3f}s")
                return 0 if run.returncode == 0 and report.startswith("PASS (") else 1
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
