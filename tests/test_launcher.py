"""Local startup checks; browser opening is intercepted in automated tests."""

from contextlib import redirect_stderr, redirect_stdout
from http.client import HTTPConnection
from io import StringIO
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from terpkeys.app import create_app
from terpkeys.launcher import LocalServer, open_when_ready, run

ROOT = Path(__file__).resolve().parents[1]


class LauncherTests(unittest.TestCase):
    def start_server(self):
        server = LocalServer("127.0.0.1", 0, create_app({}))
        worker = Thread(target=server.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def test_ready_server_opens_browser_only_after_successful_http(self):
        server = self.start_server()
        with patch("terpkeys.launcher.webbrowser.open", return_value=True) as browser:
            open_when_ready(server.server_port, Event())
        browser.assert_called_once_with(f"http://127.0.0.1:{server.server_port}/")
        self.assertEqual(server.server_address[0], "127.0.0.1")
        self.assertFalse(server.app.debug)

    def test_occupied_port_rejects_duplicate_and_keeps_original_serving(self):
        server = self.start_server()
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            LocalServer("127.0.0.1", server.server_port, create_app({}))
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        try:
            connection.request("GET", "/")
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertIn(b"TerpKeys", response.read())
        finally:
            connection.close()

    def test_unready_or_stopped_server_never_opens_browser(self):
        for stopped in (Event(), Event()):
            with patch("terpkeys.launcher.webbrowser.open") as browser, redirect_stdout(StringIO()):
                open_when_ready(0, stopped, timeout=0.01)
                stopped.set()
                open_when_ready(0, stopped)
            browser.assert_not_called()

    def test_browser_failure_provides_manual_url(self):
        server = self.start_server()
        output = StringIO()
        with patch("terpkeys.launcher.webbrowser.open", side_effect=OSError), redirect_stdout(output):
            open_when_ready(server.server_port, Event())
        self.assertIn(f"Open http://127.0.0.1:{server.server_port}/ manually", output.getvalue())

    def test_bind_failure_explains_port_and_never_opens_browser(self):
        output = StringIO()
        with patch("terpkeys.launcher.LocalServer", side_effect=SystemExit(1)), \
                patch("terpkeys.launcher.webbrowser.open") as browser, redirect_stdout(output):
            self.assertEqual(run(create_app({})), 1)
        self.assertIn("port 5000 is occupied or unavailable", output.getvalue())
        browser.assert_not_called()

    def test_ctrl_c_closes_owned_server_and_signals_browser_thread(self):
        with patch("terpkeys.launcher.LocalServer") as factory, \
                patch("terpkeys.launcher.open_when_ready") as ready, redirect_stdout(StringIO()):
            factory.return_value.serve_forever.side_effect = KeyboardInterrupt
            app = create_app({"DEBUG": True})
            self.assertEqual(run(app), 0)
        self.assertFalse(app.debug)
        factory.assert_called_once_with("127.0.0.1", 5000, app)
        factory.return_value.server_close.assert_called_once()
        self.assertTrue(ready.call_args.args[1].is_set())

    def test_browser_option_keeps_module_entry_point(self):
        from terpkeys.__main__ import main
        with patch("terpkeys.__main__.create_app") as factory, patch("terpkeys.launcher.run", return_value=0) as launch:
            self.assertEqual(main(open_browser=True), 0)
        launch.assert_called_once_with(factory.return_value)

    @unittest.skipUnless(os.name == "nt", "Windows batch launcher")
    def test_batch_missing_inputs_from_another_working_directory(self):
        with TemporaryDirectory(prefix="TerpKeys launcher ") as temp:
            root = Path(temp)
            launcher = root / "start_terpkeys.bat"
            shutil.copyfile(ROOT / "start_terpkeys.bat", launcher)
            for expected, next_file in (
                ("virtual environment is missing", ".venv/Scripts/python.exe"),
                ("fictional database is missing", "data/terpkeys-fictional-demo.sqlite3"),
                ("source files are missing", None),
            ):
                result = subprocess.run([os.environ["COMSPEC"], "/d", "/c", str(launcher)],
                                        cwd=ROOT.parent, input="", capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(expected, result.stdout)
                if next_file:
                    path = root / next_file
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.touch()


if __name__ == "__main__":
    unittest.main()
