"""Smoke tests: the app renders, and core stays free of Streamlit."""

import subprocess
import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).parent.parent


def test_app_shows_title_and_empty_state() -> None:
    app = AppTest.from_file(str(ROOT / "app.py")).run()
    assert not app.exception
    assert app.title[0].value == "Smart Document Assistant"
    assert app.info[0].value == (
        "Upload a document in the sidebar to start asking questions."
    )


def test_core_imports_without_streamlit() -> None:
    modules = [f"core.{path.stem}" for path in (ROOT / "core").glob("[!_]*.py")]
    assert modules
    code = f"import sys, {', '.join(modules)}; sys.exit('streamlit' in sys.modules)"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)
