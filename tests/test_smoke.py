"""Smoke tests: the app renders, and core stays free of Streamlit."""

import subprocess
import sys
from pathlib import Path

import pytest
import streamlit as st
from conftest import FakeEmbeddings
from streamlit.testing.v1 import AppTest

from core import ingest, registry
from core.errors import NoTextError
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
    assert "No documents yet" not in [caption.value for caption in app.sidebar.caption]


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


def upload(name: str, data: bytes) -> str:
    registry.init_db()
    return process_file(name, data).id


def test_library_ticks_documents_and_shows_details() -> None:
    first = upload("note.txt", b"hello")
    app = run_app()
    [box] = app.sidebar.checkbox
    assert (box.label, box.value) == ("note.txt", True)
    assert app.sidebar.caption[0].value.startswith("1 chunks · 20")

    box.uncheck().run()
    upload("other.md", b"more")
    app.run()
    ticks = {box.label: box.value for box in app.sidebar.checkbox}
    assert ticks == {"note.txt": False, "other.md": True}
    assert registry.get_document(first) is not None


def test_delete_asks_first() -> None:
    doc_id = upload("note.txt", b"hello")
    app = run_app()
    app.sidebar.button(key=f"delete-{doc_id}").click().run()
    assert app.sidebar.warning[0].value == "Delete note.txt?"

    app.sidebar.button(key=f"cancel-{doc_id}").click().run()
    assert not app.sidebar.warning
    assert registry.get_document(doc_id) is not None

    app.sidebar.button(key=f"delete-{doc_id}").click().run()
    app.sidebar.button(key=f"confirm-{doc_id}").click().run()
    assert registry.get_document(doc_id) is None
    assert app.sidebar.caption[0].value == "No documents yet"


def test_failed_upload_is_listed_without_a_checkbox() -> None:
    registry.init_db()
    with pytest.raises(NoTextError):
        process_file("scan.pdf", (ROOT / "tests/fixtures/no_text.pdf").read_bytes())
    app = run_app()
    assert not app.sidebar.checkbox
    assert app.sidebar.caption[0].value == "Failed: No readable text found"
