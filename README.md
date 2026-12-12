# Smart Document Assistant

Chat with any document and get instant, context-aware answers. Upload a document, ask a question in plain language, and get an answer grounded in that document with the page and passage it came from.

Built with LangChain, Ollama, FAISS and Streamlit.

**Status:** project foundation only. Upload and chat are not built yet.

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

If you change `MAX_FILE_MB`, change `maxUploadSize` in `.streamlit/config.toml` too.

**Privacy:** documents and questions stay on your machine, as long as you use local Ollama models and `OLLAMA_BASE_URL` points to this machine.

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
