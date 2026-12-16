# Development

Read `AGENTS.md` before changing code (`CLAUDE.md` holds the same text). It holds the project rules. This page covers the parts you'll use every day.

## Checks

One command runs everything CI runs:

```
python scripts/check.py
```

It runs `ruff check`, `ruff format --check`, `mypy` and `pytest`, then prints a summary of each step and the test counts, for example `295 of 295 tests passed, 0 failed, 0 errors, 0 skipped or xfailed`. It fails if any step fails, and also if any test was skipped or marked xfail, so a known bug can't sit in the suite as an expected failure.

| Task | Command |
|---|---|
| Fix lint and formatting | `ruff check --fix .` then `ruff format .` |
| Type check only | `mypy` |
| Tests only | `pytest` |

Settings for ruff, mypy and pytest are in `pyproject.toml`. Ruff requires type hints on every function, and mypy checks them.

## CI

`.github/workflows/ci.yml` runs `python scripts/check.py` on Python 3.12 for every pull request to `main`, every push to `main`, and on demand. Tests use fakes, so CI doesn't need Ollama. Run the check locally before you push so it passes first time.

## Tests

Every module in `core/` has a test file in `tests/`. Tests use fake embeddings and a fake chat model (`tests/conftest.py`), so they never need Ollama running.

Sample files for each type are in `tests/fixtures/`, along with `eval_handbook.pdf` for the answer-quality eval, `no_text.pdf` for the scanned-PDF case, and an old-format index in `legacy_index/` for the migration test.

When you fix a bug, add a test that fails before the fix and passes after it.

## Rules for code

The full list is in `AGENTS.md`. The main ones:

- `ui/` and `app.py` hold Streamlit code only. All logic goes in `core/`, and nothing in `core/` imports `streamlit`.
- SQLite is touched only through `core/registry.py`, with `?` parameters and never f-strings in SQL. FAISS is touched only through `core/vectorstore.py`.
- Prompt text lives only in `core/prompts.py`. Ollama objects are created only in `core/providers.py`.
- Raise the exceptions in `core/errors.py`, catch them in `ui/`, and show the wording from `DESIGN.md` section 7. Users never see tracebacks or raw provider errors.
- Deleting a document always removes its vectors, its rows and its file.
- New packages need approval. Pin exact versions in `requirements.txt`.
- Never log document text, prompts or secrets.
- When behaviour, the schema, settings or public functions change, update the matching `.md` file in the same change.

## Dependencies and imports

Pinned versions are in `requirements.txt`. LangChain changes its import paths often, so these are the ones checked against the pinned versions:

| Import from | Names |
|---|---|
| `faiss` | `IndexFlatL2`, `IDSelectorBatch`, `read_index`, `write_index` |
| `pypdf` | `PdfReader` |
| `docx2txt` | `process` |
| `langchain_text_splitters` | `RecursiveCharacterTextSplitter` |
| `langchain_ollama` | `ChatOllama`, `OllamaEmbeddings` |
| `langchain_core.embeddings` | `DeterministicFakeEmbedding` (tests) |
| `langchain_core.language_models.fake_chat_models` | `GenericFakeChatModel` (tests) |

`langchain-community` isn't used. LangChain stopped maintaining it, so FAISS and the PDF and Word readers are called directly.

## Git workflow

- Never commit or push to `main`. Branch from the latest `main` (`feat/...`, `fix/...`), run the checks, and open a pull request.
- Keep commits small, one change each, with messages like `fix: short summary`. The prefixes are `feat`, `fix`, `refactor`, `test`, `docs` and `chore`.
- Never commit `.env` or `data/`.

## What's out of scope for now

These are listed in `PRD.md` as later work: user accounts, OCR for scans, saved chat history, web and cloud-drive sources, understanding tables and images, hybrid keyword and vector search, rerankers, cloud model providers, and Docker. Some of them would change the architecture, so check with the project owner before starting one.
