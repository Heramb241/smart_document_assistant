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
