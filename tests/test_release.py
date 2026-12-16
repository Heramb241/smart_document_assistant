"""Release checks from Phase 13 that run without Ollama."""

import logging
import tomllib
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from conftest import FakeEmbeddings
from test_qa import FakeChat

from core import qa, registry, vectorstore
from core.config import Settings
from core.ingest import process_file
from core.loaders import load_file
from core.prompts import NOT_FOUND
from scripts import run_eval
from scripts.run_eval import is_correct, is_refusal, load_cases

FIXTURES = Path(__file__).parent / "fixtures"
STREAMLIT_CONFIG = Path(__file__).parent.parent / ".streamlit" / "config.toml"


def test_eval_set_matches_the_document() -> None:
    cases = load_cases()
    pages = load_file(Path(__file__).parent.parent / cases["document"])
    assert len(cases["answerable"]) >= 10
    assert len(cases["not_in_document"]) >= 10
    for case in cases["answerable"]:
        text = pages[case["page"] - 1].page_content
        answer = f"{text} [eval_handbook.pdf, p. {case['page']}]"
        assert is_correct(answer, case["page"], case["expect"]), case["question"]


@pytest.mark.parametrize(
    ("answer", "correct"),
    [
        ("You get 27 days [eval_handbook.pdf, p. 3].", True),
        ("You get 27 days [eval_handbook.pdf, p.3].", True),
        ("You get 27 days.", False),
        ("You get 27 days [eval_handbook.pdf, p. 30].", False),
        ("You get 25 days [eval_handbook.pdf, p. 3].", False),
    ],
)
def test_correct_needs_the_fact_and_the_page(answer: str, correct: bool) -> None:
    assert is_correct(answer, 3, ["27"]) is correct


def test_refusal_ignores_apostrophe_style() -> None:
    assert is_refusal(NOT_FOUND)
    assert is_refusal(NOT_FOUND.replace("'", "’"))
    assert not is_refusal("The dress code is casual.")


def docx(text: str) -> bytes:
    """A minimal DOCX: just the document part, which is all docx2txt reads."""
    body = "".join(
        f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in text.split("\n")
    )
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
    )
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


def sample_files() -> dict[str, bytes]:
    """Ten files across the four supported types."""
    files = {
        name: (FIXTURES / name).read_bytes()
        for name in (
            "sample.pdf",
            "eval_handbook.pdf",
            "sample.txt",
            "sample.md",
            "sample.docx",
        )
    }
    files["unicode.txt"] = "Grüße aus Tromsø. 価格は 500 円です。 🙂".encode()
    files["windows.txt"] = b"Line one\r\nLine two\r\n\r\nLine three"
    files["long.txt"] = ("A sentence about tents and sleeping bags. " * 400).encode()
    files["table.md"] = b"# Prices\n\n| Item | EUR |\n|---|---|\n| Tent | 300 |\n"
    files["policy.docx"] = docx("Travel policy\nBook trains for short trips.")
    return files


def test_ten_sample_files_index_without_crashing(fake: FakeEmbeddings) -> None:
    registry.init_db()
    files = sample_files()
    assert len(files) == 10
    assert {Path(name).suffix for name in files} == {".pdf", ".txt", ".md", ".docx"}
    for name, data in files.items():
        assert process_file(name, data).status == "ready", name
    ready = [doc.id for doc in registry.list_documents() if doc.status == "ready"]
    assert len(ready) == 10
    assert vectorstore.get_retriever(ready, 4).invoke("tents")


def test_logs_hold_no_document_text_or_prompts(
    fake: FakeEmbeddings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "The refund window is 30 days."
    question = "How long is the refund window for orders?"
    model = FakeChat(replies=["It is 30 days [sample.pdf, p. 1]."])

    def get_fake(settings: Settings, streaming: bool = True) -> FakeChat:
        return model

    monkeypatch.setattr(qa, "get_llm", get_fake)
    with caplog.at_level(logging.DEBUG):
        registry.init_db()
        record = process_file("sample.pdf", (FIXTURES / "sample.pdf").read_bytes())
        answer = qa.answer_question(question, [], [record.id])
        "".join(answer.tokens)
    logged = "\n".join(entry.getMessage() for entry in caplog.records)
    assert caplog.records
    for private in (secret, "refund window", question, "Answer only from the context"):
        assert private not in logged


def test_eval_script_scores_a_run(
    fake: FakeEmbeddings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cases = load_cases()
    replies = [
        " and ".join(entry.split("|")[0] for entry in case["expect"])
        + f" [eval_handbook.pdf, p. {case['page']}]."
        for case in cases["answerable"]
    ]
    replies[0] = "I think it was 1999."
    replies += [NOT_FOUND] * len(cases["not_in_document"])
    model = FakeChat(replies=replies)

    def get_fake(settings: Settings, streaming: bool = True) -> FakeChat:
        return model

    monkeypatch.setattr(qa, "get_llm", get_fake)
    monkeypatch.setenv("DATA_DIR", "unused")
    assert run_eval.main() == 0
    report = capsys.readouterr().out
    answerable, refused = len(cases["answerable"]), len(cases["not_in_document"])
    assert (
        f"Answered with the right fact and page: {answerable - 1}/{answerable}"
        in report
    )
    assert f"Refused questions not in the document: {refused}/{refused}" in report
    assert "Target 90% on both: met" in report


def test_server_only_serves_this_computer() -> None:
    config = tomllib.loads(STREAMLIT_CONFIG.read_text(encoding="utf-8"))
    server = config["server"]
    assert server["address"] == "localhost"
    # Without this list a web page could reach the app by pointing its own name at
    # 127.0.0.1 (DNS rebinding), and read or delete documents.
    assert set(server["allowedHosts"]) == {"localhost", "127.0.0.1", "::1"}
    assert server.get("enableXsrfProtection", True) is True
    assert server.get("enableCORS", True) is True


def test_browser_shows_no_tracebacks_and_sends_no_usage_stats() -> None:
    config = tomllib.loads(STREAMLIT_CONFIG.read_text(encoding="utf-8"))
    assert config["client"]["showErrorDetails"] == "none"
    assert config["browser"]["gatherUsageStats"] is False


ROOT = Path(__file__).parent.parent


def test_docker_publishes_the_app_on_this_computer_only() -> None:
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    # Without 127.0.0.1, Docker opens the port to the whole network.
    ports = [line.strip() for line in compose.splitlines() if ":8501:" in line]
    assert ports == ['- "127.0.0.1:8501:8501"']
    # Ollama's port stays inside Docker, reachable only by the app.
    assert "11434:" not in compose


def test_docker_image_holds_no_secrets_or_documents() -> None:
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for path in (".env", ".streamlit/secrets.toml", "data/", ".git/"):
        assert path in ignored


def test_docker_image_runs_as_a_normal_user() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "\nUSER app\n" in dockerfile
    assert "/_stcore/health" in dockerfile
