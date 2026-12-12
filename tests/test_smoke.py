"""Smoke tests: the app renders, and core stays free of Streamlit."""

import subprocess
import sys
from pathlib import Path

import pytest
import streamlit as st
from conftest import FakeEmbeddings
from streamlit.testing.v1 import AppTest

from core import ingest, registry
from core.ingest import process_file

ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def fresh_process(fake: FakeEmbeddings) -> None:
    """Each test starts like a new app process, with an empty data folder."""
    st.cache_resource.clear()


def run_app() -> AppTest:
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not app.exception
    return app


def test_first_launch_shows_the_empty_state() -> None:
    app = run_app()
    assert app.title[0].value == "Smart Document Assistant"
    assert app.info[0].value == (
        "Upload a document in the sidebar to start asking questions."
    )
    assert app.caption[0].value == "Tap › to upload."
    assert [header.value for header in app.sidebar.subheader] == [
        "Upload documents",
        "Documents",
    ]
    assert app.sidebar.caption[0].value == "No documents yet"
    assert app.sidebar.expander[0].label == "Settings"


def test_empty_state_hides_once_a_document_exists() -> None:
    registry.init_db()
    process_file("note.txt", b"hello")
    app = run_app()
    assert not app.info
    assert not app.sidebar.caption


def test_startup_cleanup_runs_once_per_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    cleanup = ingest.cleanup_stuck

    def counted() -> int:
        calls.append("cleanup")
        return cleanup()

    monkeypatch.setattr(ingest, "cleanup_stuck", counted)
    run_app()
    run_app()  # A second browser session in the same process.
    assert calls == ["cleanup"]


def test_core_imports_without_streamlit() -> None:
    modules = [f"core.{path.stem}" for path in (ROOT / "core").glob("[!_]*.py")]
    assert modules
    code = f"import sys, {', '.join(modules)}; sys.exit('streamlit' in sys.modules)"
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)
