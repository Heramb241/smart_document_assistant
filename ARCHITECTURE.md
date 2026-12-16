# ARCHITECTURE.md: Smart Document Assistant

> How it's built. Simplest thing that works reliably. One Python process, no separate backend server, no microservices.

## 1. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.12+ | Everything in the stack is Python-first |
| UI | Streamlit | Chat components built in, fastest path to a usable app |
| RAG orchestration | LangChain (split packages: `langchain-core`, `langchain-ollama`, `langchain-text-splitters`) | Splitters, retrievers and provider wrappers in one place. The `langchain` package itself is not used. `langchain-community` is no longer used either: LangChain stopped maintaining it, and it has no FAISS or loader replacement package |
| Vector store | FAISS (`faiss-cpu`) through a small wrapper in `core/vectorstore.py` | Fast, local, no server, saves to disk |
| Arrays | `numpy` | FAISS takes and returns numpy arrays. Already a dependency of `faiss-cpu` |
| LLM + embeddings | Ollama (local) | Free, and documents stay on the machine |
| Ollama client | `ollama` | Its `ResponseError` is caught in `core/providers.py` and `core/qa.py`. Already a dependency of `langchain-ollama`, pinned because the code imports it |
| HTTP client | `httpx` | Ollama health check. Already a dependency of `ollama` |
| Metadata store | SQLite (stdlib `sqlite3`) | Document registry. Zero setup |
| PDF parsing | `pypdf` (`PdfReader`) | Pure Python, page numbers included |
| DOCX parsing | `docx2txt` (`docx2txt.process`) | Simple and light |
| Config | `python-dotenv` + `pydantic-settings` (and `pydantic`, which the code imports directly) | Typed settings from `.env` |
| Tests | `pytest` | Standard |
| Lint/format | `ruff` | One tool for both |
| Type check | `mypy` | Checks the type hints are correct |

Pin exact versions in `requirements.txt` at setup. LangChain moves fast, so check the current import paths then instead of trusting old tutorials.

## 2. High-level architecture

```
          ┌──────────────────────────────┐
          │        Streamlit UI          │  app.py + ui/
          └──────────────┬───────────────┘
                         │ calls
          ┌──────────────▼───────────────┐
          │        Service layer         │  core/
          │  ingest.py   qa.py   docs.py │
          └───┬───────────┬──────────┬───┘
              │           │          │
   ┌──────────▼──┐  ┌─────▼─────┐ ┌──▼─────────┐
   │ FAISS index │  │  SQLite   │ │ LLM / Emb. │
   │  data/index │  │ registry  │ │ providers  │
   └─────────────┘  └───────────┘ └─────┬──────┘
                                        │
                                     Ollama
```

Rule: **UI never talks to FAISS, SQLite or providers directly.** It only calls functions in `core/`.

## 3. Data flow

### Ingestion
1. UI receives uploaded file bytes.
2. `ingest.process_file()` computes SHA-256. If the hash is in the registry, return "already indexed". While confidential documents are locked and the match is confidential, the UI says "is ready" instead, so the upload does not reveal the hidden document.
3. Insert a row in the SQLite `documents` table (status `processing`) and save the original to `data/uploads/{doc_id}{ext}`.
4. Load with the matching loader → list of LangChain `Document`s with `page` metadata.
5. If total extracted text is empty → raise `NoTextError`.
6. Split with `RecursiveCharacterTextSplitter` (size/overlap from settings).
7. Add metadata to each chunk: `doc_id`, `source` (file name), `page`, `chunk_index`.
8. Store the chunk ids in SQLite, then embed and add to FAISS. Save index to `data/index/`.
9. Set the row's status to `ready`. If any step fails, set it to `failed` and remove the saved file.
10. Steps 7–9 happen in a write-then-commit order: index saved to a temp folder and swapped in only on success, so a failure never corrupts the live index.

### Question answering
1. UI sends question + chat history + selected `doc_ids`.
2. Name check (`core/terms.py`): if a word of the question appears nowhere in the selected documents (ignoring case, plurals and common words), the LLM lists the names in the question at temperature 0. A name that holds such a word isn't in the documents, so the reply is "I couldn't find "<name>" in the selected documents." plus up to three close names from the documents, and nothing is searched or answered. When every word is in the documents, no model call is made. Meaning-based search alone treats "Sonambekar" and "Somthankar" as the same.
3. If history exists, LLM rewrites the question into a standalone question. If the rewrite differs, it gets the same name check, so a wrong name from the history can't come back.
4. Retriever searches FAISS with a metadata filter on `doc_id in selected`, top-k. Chunks that contain a rare code or number from the question (a word with a digit, found in at most k chunks, such as "7090") come first, then the nearest chunks by embedding. Embeddings alone often miss exact codes.
5. Build prompt: system rules + retrieved chunks (with file/page labels) + question. The rules include "a similar name is a different name".
6. Stream LLM response back to UI.
7. Return sources (the retrieved chunks' metadata + snippet) for display.

## 4. Folder structure

```
smart-doc-assistant/
├── app.py                     # Streamlit entry point, wires UI to core
├── ui/
│   ├── components.py          # upload_panel, doc_list, source_list, settings_panel…
│   └── state.py               # st.session_state helpers
├── core/
│   ├── config.py              # Settings (pydantic-settings) loaded from .env
│   ├── providers.py           # get_llm(), get_embeddings() factory for Ollama
│   ├── loaders.py             # file type → loader, text extraction
│   ├── ingest.py              # process_file(), reindex_all()
│   ├── vectorstore.py         # load/save/add/delete/search on FAISS
│   ├── registry.py            # SQLite document registry CRUD
│   ├── docs.py                # delete() a document everywhere
│   ├── confidential.py        # password, lockout and idle rules for confidential docs
│   ├── qa.py                  # answer_question() → stream + sources
│   ├── terms.py               # names in a question checked against the documents
│   ├── prompts.py             # all prompt templates in one place
│   └── errors.py              # custom exceptions
├── data/                      # gitignored
│   ├── uploads/
│   ├── index/
│   └── app.db
├── tests/
│   ├── fixtures/              # small sample PDF, DOCX, TXT, MD
│   ├── conftest.py            # shared fakes
│   ├── test_config.py
│   ├── test_smoke.py
│   ├── test_providers.py
│   ├── test_vectorstore.py
│   ├── test_loaders.py
│   ├── test_ingest.py
│   ├── test_registry.py
│   ├── test_docs.py
│   ├── test_ui.py
│   ├── test_qa.py
│   ├── test_terms.py
│   ├── test_confidential.py
│   ├── test_release.py        # Phase 13 checks that run without Ollama
│   └── eval_questions.json    # eval set for fixtures/eval_handbook.pdf
├── .github/workflows/ci.yml   # runs scripts/check.py on pull requests to main
├── .streamlit/config.toml
├── Dockerfile                 # app image, see section 14
├── compose.yaml               # runs the image on 127.0.0.1:8501, optional Ollama service
├── .dockerignore              # keeps .env, secrets and data/ out of the image
├── .env.example
├── .gitignore
├── pyproject.toml             # ruff, mypy and pytest settings
├── scripts/
│   ├── check.py               # lint, format check, type check, tests
│   └── run_eval.py            # answer-quality eval against local Ollama
├── requirements.txt
├── README.md
└── PRD.md, DESIGN.md, ARCHITECTURE.md, DATABASE.md, API.md, AGENTS.md
```

## 5. Database interaction

- SQLite for the document registry, accessed only through `core/registry.py`.
- FAISS for vectors, accessed only through `core/vectorstore.py`.
- One FAISS index for all documents, filtered by `doc_id` metadata. Simple, and fine for hundreds of documents.
- **Deleting a doc:** `core/vectorstore.py` removes the vectors by chunk id. Store chunk ids per document in SQLite so deletion is exact.
- See DATABASE.md.

## 6. Authentication / authorization

- **Always:** `.streamlit/config.toml` sets `server.address = "localhost"`, so other devices on the network can't open the app. `server.allowedHosts` only accepts `localhost`, `127.0.0.1` and `::1` in the Host header, so a web page can't reach the app by pointing its own domain at 127.0.0.1 (DNS rebinding).
- **Confidential documents:** the user can tag a document confidential at upload or later with a toggle in the library. Tagging needs `APP_PASSWORD`, read from `.streamlit/secrets.toml` or the environment through `core/config.py` (`app.py` calls `st.secrets.load_if_toml_exists()` first, which puts root-level secrets into the environment).
  - Tagged documents are hidden from the library, search, chat and sources until the user enters the password. The check uses `hmac.compare_digest` and the unlock is kept in session state.
  - After `UNLOCK_MAX_TRIES` (5) wrong passwords in a row, unlocking is blocked for `UNLOCK_LOCKOUT_MINUTES` (15). The count is shared by all browser sessions of the app process, so a new tab doesn't reset it.
  - After `IDLE_LOCK_MINUTES` (15) with no activity they lock again. A fragment checks every 30 s, so they leave the screen even if nobody clicks. Locking clears the chat.
  - `DELETE_CONFIDENTIAL_ON_END=true` (off by default) deletes all confidential documents when they lock, when nobody has used them for `IDLE_LOCK_MINUTES` (a background timer, which also covers a closed tab), and on the next app start.
  - With no tagged documents none of this runs: no password prompt, no idle check work, no cleanup.
- **If deployed for a team (optional, small):** the same password could gate the whole app. Not real multi-user; everyone shares one library.
- **v2:** real auth (e.g. `streamlit-authenticator` or an OIDC provider) plus `owner_id` on documents and per-user FAISS indexes.

## 7. "API" architecture

No HTTP API in MVP. The internal API is the set of public functions in `core/`. Signatures in API.md. If a REST API is needed later, wrap `core/` with FastAPI without changing it.

## 8. External services

| Service | Used for | Called from |
|---|---|---|
| Ollama | Chat + embeddings (local) | `core/providers.py` only |

## 9. AI architecture (RAG)

- **Pattern:** retrieval-augmented generation with history-aware question rewriting.
- **Chunking:** `RecursiveCharacterTextSplitter`, chunk 1000 / overlap 150 characters (tune after testing).
- **Retrieval:** FAISS similarity search, k=4, filter by selected docs. Optionally MMR later if answers repeat themselves.
- **Prompt rules (in `prompts.py`):**
  - Answer only from the provided context.
  - If the context doesn't contain the answer, say "I couldn't find this in the selected documents."
  - Mention the file and page when stating facts.
  - Be concise.
- **Temperature:** default 0.1 for factual answers.
- **Embedding model lock:** store the embedding model name with the index. If settings change, block search and ask for re-index (embeddings from different models can't be mixed).
- **Context budget:** chat history limited to the last 6 messages.

## 10. Environment configuration

`.env.example`:
```
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_CHAT_MODEL=             # e.g. a model you've pulled with `ollama pull`
OLLAMA_EMBED_MODEL=            # e.g. an embedding model you've pulled
CHUNK_SIZE=1000
CHUNK_OVERLAP=150
TOP_K=4
TEMPERATURE=0.1
MAX_FILE_MB=50
DATA_DIR=./data
APP_PASSWORD=                  # unlocks confidential documents; better in .streamlit/secrets.toml
UNLOCK_MAX_TRIES=5
UNLOCK_LOCKOUT_MINUTES=15
IDLE_LOCK_MINUTES=15
DELETE_CONFIDENTIAL_ON_END=false
```

## 11. Error handling

- Custom exceptions in `core/errors.py`: `UnsupportedFileError`, `FileTooLargeError`, `NoTextError`, `ProviderUnavailableError`, `EmbeddingMismatchError`, `RegistryUnreadableError`, `UnlockBlockedError`.
- `core/` raises these; `ui/` catches them and shows the copy from DESIGN.md §7.
- Unknown exceptions: log full traceback to console, show a generic "Something went wrong" message. Never show secrets or raw provider responses.
- Provider calls: timeout 300 s (local models on a CPU are slow to start answering), retry up to 2 times on 5xx with backoff.

## 12. Security boundaries

- Secrets only in `.env` (local) or `st.secrets` (cloud). `.env` and `data/` in `.gitignore`.
- The index is stored as `index.faiss` plus `chunks.json`, so loading it runs no pickle. An index from before that change (`index.pkl`) is read once with an unpickler that allows only LangChain `Document` objects, then rewritten in the new format. **Only load indexes the app created itself, from `DATA_DIR`. Never load an index file from an upload or URL.**
- Validate file extension and size before saving. Sanitize file names (use `doc_id` on disk, keep original name only as metadata).
- A DOCX whose text parts would unpack to more than 100 MB is refused before it is read (`MAX_DOCX_TEXT_BYTES` in `core/loaders.py`), so a small zip bomb can't use up the memory and stop the app.
- `.streamlit/config.toml` sets `client.showErrorDetails = "none"`, so an unexpected error never shows a traceback in the browser (it is still logged in the terminal), and `browser.gatherUsageStats = false`, so the page sends no usage statistics to Streamlit.
- Uploaded content goes into prompts. Treat document text as data: the system prompt tells the model to ignore instructions inside documents.
- Answers are shown as markdown, but link and image syntax is escaped, and an invisible word joiner (U+2060) breaks bare web and email addresses so Streamlit doesn't turn them into links (`safe_answer` in `ui/components.py`). Source snippets get the same treatment. A copied address contains that invisible character. A planted instruction could otherwise make the model write an image that loads from another site, or a link that carries document text in its address.

## 13. Testing approach

- Unit: loaders (each file type), splitter config, registry CRUD, provider factory.
- Integration: ingest a fixture → search → correct chunk returned. Use a fake embeddings class (LangChain has `FakeEmbeddings`) so tests don't need Ollama running.
- QA eval: a small `tests/eval_questions.json` (question, expected page) run manually against a running Ollama.
- Manual: UI states checklist from DESIGN.md §7.

## 14. Deployment

- **MVP:** run locally with `streamlit run app.py`.
- **Docker:** `Dockerfile` and `compose.yaml`, based on Streamlit's Docker guide. The image runs as a non-root user and holds no secrets or documents (`.dockerignore` leaves out `.env`, `.streamlit/secrets.toml` and `data/`). `DATA_DIR` is `/app/data`, a named volume (`app-data`). Streamlit listens on `0.0.0.0` inside the container, and compose publishes port 8501 on `127.0.0.1` only, so the app still can't be opened from other devices. `server.allowedHosts` is unchanged. `OLLAMA_BASE_URL` is set in compose: `http://host.docker.internal:11434` for Ollama on the host, or `http://ollama:11434` for the optional `ollama` service (compose profile `ollama`, port not published). See README "Run with Docker".
- **Later:** cloud hosting. Needs a login for the whole app and HTTPS first (PRD section 8).

## 15. MVP vs future

| MVP | Later |
|---|---|
| One process, Streamlit | FastAPI backend + any frontend |
| One FAISS index, local disk | Per-user indexes or a hosted vector DB |
| SQLite registry | Postgres |
| No auth | Real auth + owners |
| Text only | OCR, tables, images |
