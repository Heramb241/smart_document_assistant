# Smart Document Assistant

Chat with any document and get instant, context-aware answers. Upload a document, ask a question in plain language, and get an answer grounded in that document with the page and passage it came from.

Built with LangChain, Ollama, FAISS and Streamlit.

**Status:** upload, chat with sources and settings work. Evaluation is still to do.

## Setup

Needs Python 3.11 or newer and [Ollama](https://ollama.com). Commands are for PowerShell, run from the project folder.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
Copy-Item .env.example .env
streamlit run app.py
```

On macOS or Linux, use `source .venv/bin/activate` and `cp .env.example .env`.

Then pull a chat model and an embedding model with `ollama pull <model>`, and set `OLLAMA_CHAT_MODEL` and `OLLAMA_EMBED_MODEL` in `.env`.

## Changing models

Pull any model first, for example `ollama pull qwen2.5:7b` or `ollama pull bge-m3`. `ollama list` shows what you have.

Open **Settings** at the bottom of the sidebar to pick the chat model, the embedding model, how many passages each answer uses (top-k) and the temperature. The lists show the models Ollama has pulled, and you can type another name. Changes apply right away to your browser tab, with no restart. To change the defaults for every session, edit `.env`.

If you pick a model that isn't pulled, the panel tells you the `ollama pull` command to run.

Documents are searched with the embedding model they were indexed with. When you switch the embedding model, the app shows a warning and a **Re-index all** button. Re-indexing reads the stored files again and rebuilds the search index with the new model. Until it finishes, the old index stays in place.

If you change `MAX_FILE_MB`, change `maxUploadSize` in `.streamlit/config.toml` too.

**Privacy:** documents and questions stay on your machine, as long as you use local Ollama models and `OLLAMA_BASE_URL` points to this machine.

## Evaluation

`python -m scripts.run_eval` checks answer quality against your local Ollama, using the models in `.env`. It indexes `tests/fixtures/eval_handbook.pdf` (a made-up 12-page employee handbook) into a temporary folder, asks the 15 answerable and 10 "not in the document" questions in `tests/eval_questions.json`, and prints each answer with PASS or FAIL. Your own documents are not touched.

- An answer passes if it has the expected fact and cites the right page, like `[eval_handbook.pdf, p. 3]`.
- A "not in the document" question passes if the answer is the refusal "I couldn't find this in the selected documents."
- The target is 90% on both (PRD section 13). The script exits with 0 if it's met, 1 if not, and 2 if Ollama can't be reached.

The report also shows how long indexing took and how long each answer took to start. Read the failures yourself too: the check looks for numbers and page tags, so a right answer worded differently can fail.

## Release check (Phase 13)

| Check | How | Status |
|---|---|---|
| 9/10 answered with the right page | `python -m scripts.run_eval` | To run on a machine with Ollama |
| 9/10 refusals for questions not in the document | `python -m scripts.run_eval` | To run on a machine with Ollama |
| No crashes on 10 sample files across the four types | `tests/test_release.py` | Passes |
| No document text or prompts in the logs | `tests/test_release.py` | Passes |
| Indexing and first-token timing (PRD section 6) | Eval report, plus a 100-page PDF by hand | To run. Then update PRD section 6 |
| Works with the network off | Turn off Wi-Fi, upload and ask | To run |
| New user gets a first answer within 2 minutes | Fresh clone, follow Setup | To run |
| DESIGN section 7 and PRD section 11 states | Tests plus a manual pass | Two gaps, see below |

Gaps found in the review of DESIGN section 7 and PRD section 11:

- PRD section 11 asks for "Registry unreadable → offer reset". This isn't built. A broken database shows "Something went wrong. Try again."
- The upload empty state in PRD section 11 says "Drop a PDF, DOCX, TXT or MD file". The app shows Streamlit's own drop zone text, and the types appear as help text below it.
- When Ollama runs out of memory while loading a model, the app shows only "Something went wrong. Try again."

## Development

| Task | Command |
|---|---|
| Lint, format check, type check and tests | `python scripts/check.py` |
| Fix lint and formatting | `ruff check --fix .` then `ruff format .` |
| Type check only | `mypy` |
| Tests only | `pytest` |

Ruff requires type hints on every function and mypy checks them. Settings for both are in `pyproject.toml`.

Checked import paths for the pinned versions:

| Import from | Names |
|---|---|
| `langchain_community.vectorstores` | `FAISS` |
| `langchain_community.document_loaders` | `PyPDFLoader`, `Docx2txtLoader`, `TextLoader` |
| `langchain_text_splitters` | `RecursiveCharacterTextSplitter` |
| `langchain_ollama` | `ChatOllama`, `OllamaEmbeddings` |
| `langchain_core.embeddings` | `DeterministicFakeEmbedding` (tests) |
| `langchain_core.language_models.fake_chat_models` | `GenericFakeChatModel` (tests) |

FAISS metadata filters accept a list: `filter={"doc_id": ["id1", "id2"]}`.

Project docs: PRD.md, DESIGN.md, ARCHITECTURE.md, DATABASE.md, API.md and AGENTS.md.
