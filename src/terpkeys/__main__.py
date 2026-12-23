"""Run only on loopback, without the debugger or reloader."""

from .app import create_app


def main(open_browser=False):
    if open_browser:
        from .launcher import run
        return run(create_app())
    create_app().run(host="127.0.0.1", port=5000, debug=False,
                     use_debugger=False, use_reloader=False, load_dotenv=False)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run TerpKeys locally.")
    parser.add_argument("--open-browser", action="store_true",
                        help="Open the local website after the server responds.")
    raise SystemExit(main(open_browser=parser.parse_args().open_browser))
