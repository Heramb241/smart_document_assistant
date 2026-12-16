# Smart Document Assistant

Chat with any document and get instant, context-aware answers. Upload a document, ask a question in plain language, and get an answer grounded in that document with the page and passage it came from.

Built with LangChain, Ollama, FAISS and Streamlit.

**Status:** upload, chat with sources and settings work. The answer-quality targets are met. Speed targets and two release checks are still open.

## Setup

Needs Python 3.12 or newer (the pinned numpy needs it) and [Ollama](https://ollama.com). Commands are for PowerShell, run from the project folder.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
Copy-Item .env.example .env
streamlit run app.py
```

On macOS or Linux, use `source .venv/bin/activate` and `cp .env.example .env`.

Then pull a chat model and an embedding model with `ollama pull <model>`, and set `OLLAMA_CHAT_MODEL` and `OLLAMA_EMBED_MODEL` in `.env`.

## Run with Docker

Needs [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine with Compose on Linux). It follows [Streamlit's Docker guide](https://docs.streamlit.io/deploy/tutorials/docker). From the project folder:

```powershell
Copy-Item .env.example .env   # then set OLLAMA_CHAT_MODEL and OLLAMA_EMBED_MODEL
docker compose up -d --build
```

Open http://localhost:8501. Stop it with `docker compose down`.

- **Only this computer.** `compose.yaml` publishes the port on `127.0.0.1`, so other devices on the network still can't open the app. Inside the container Streamlit listens on `0.0.0.0`, because Docker can't forward the port otherwise. The `allowedHosts` list in `.streamlit/config.toml` still applies, so open the app as `localhost` or `127.0.0.1`.
- **Ollama on this computer.** The container reaches it at `http://host.docker.internal:11434`, set in `compose.yaml`. `OLLAMA_BASE_URL` in `.env` is ignored in Docker, because `localhost` inside the container is the container. This works with Docker Desktop on Windows and macOS as it is. On Linux, Ollama only listens on 127.0.0.1 by default, so the container can't reach it. Use the Ollama container below instead.
- **Ollama in a container too.** Add `DOCKER_OLLAMA_URL=http://ollama:11434` to `.env`, then run `docker compose --profile ollama up -d --build` and pull the models with `docker compose exec ollama ollama pull <model>`. The models are stored in the `ollama-models` volume. Ollama's port is not published, so only the app can reach it.
- **Your documents** are stored in the `app-data` volume, not in `data/`. They stay when you stop or rebuild the container. `docker compose down -v` deletes them.
- **Password.** `.streamlit/secrets.toml` and `.env` are kept out of the image (`.dockerignore`). In Docker, put `APP_PASSWORD` in `.env`, which compose passes in when the container starts.
- **After a code change,** run `docker compose up -d --build` again.

More detail, including what to do when it doesn't start: [wiki/Running-with-Docker.md](wiki/Running-with-Docker.md).

## Changing models

Pull any model first, for example `ollama pull qwen3:1.7b` for chat and `ollama pull nomic-embed-text` for embeddings. These two meet the targets in PRD section 6 on a 16 GB laptop. Bigger models such as `qwen2.5:7b` need more free memory and answer much more slowly. `ollama list` shows what you have.

Open **Settings** at the bottom of the sidebar to pick the chat model, the embedding model, how many passages each answer uses (top-k) and the temperature. The lists show the models Ollama has pulled, and you can type another name. Changes apply right away to your browser tab, with no restart. To change the defaults for every session, edit `.env`.

If you pick a model that isn't pulled, the panel tells you the `ollama pull` command to run.

Documents are searched with the embedding model they were indexed with. When you switch the embedding model, the app shows a warning and a **Re-index all** button. Re-indexing reads the stored files again and rebuilds the search index with the new model. Until it finishes, the old index stays in place.

If you change `MAX_FILE_MB`, change `maxUploadSize` in `.streamlit/config.toml` too.

## Confidential documents

Tag a document as confidential and it stays hidden until you enter a password. Untagged documents work as before, with no password.

1. Set a password. The safest place is `.streamlit/secrets.toml` (gitignored):

   ```toml
   APP_PASSWORD = "pick a long password"
   ```

   `APP_PASSWORD` in `.env` works too. Restart the app after setting it.
2. Tick **Mark new uploads as confidential** before you drop a file, or turn on the **Confidential** toggle under a document in the library.
3. Confidential documents disappear from the library, search and chat. Enter the password under the library to unlock them, and use **Lock confidential documents** when you're done.

After 5 wrong passwords in a row, unlocking is blocked for 15 minutes. After 15 minutes without activity, confidential documents lock again and the chat is cleared. Set `DELETE_CONFIDENTIAL_ON_END=true` to delete confidential documents (file, search index entries and database row) when they lock, when nobody has used them for 15 minutes, and when the app starts. The numbers can be changed in `.env` (see `.env.example`).

The app only listens on this computer (`server.address = "localhost"` in `.streamlit/config.toml`), so other devices on your network can't open it. It also only answers to the names `localhost`, `127.0.0.1` and `::1`, so a web page you visit can't reach it by pointing its own domain at your computer. Locked documents are hidden in the app but still stored as plain files in `data/`, so turn on drive encryption such as BitLocker if the laptop could be lost.

**Privacy:** documents and questions stay on your machine, as long as you use local Ollama models and `OLLAMA_BASE_URL` points to this machine.

## Evaluation

`python -m scripts.run_eval` checks answer quality against your local Ollama, using the models in `.env`. It indexes `tests/fixtures/eval_handbook.pdf` (a made-up 12-page employee handbook) into a temporary folder, asks the 16 answerable and 13 "not in the document" questions (three of them use a wrong name) in `tests/eval_questions.json`, and prints each answer with PASS or FAIL. Your own documents are not touched.

- An answer passes if it has the expected fact and cites the right page, like `[eval_handbook.pdf, p. 3]`.
- A "not in the document" question passes if the answer is the refusal "I couldn't find this in the selected documents."
- The target is 90% on both (PRD section 13). The script exits with 0 if it's met, 1 if not, and 2 if Ollama can't be reached.

The report also shows how long indexing took and how long each answer took to start. Read the failures yourself too: the check looks for numbers and page tags, so a right answer worded differently can fail.

## Release check (Phase 13)

| Check | How | Status |
|---|---|---|
| 9/10 answered with the right page | `python -m scripts.run_eval` | Passes: 16/16 (2026-12-15, `qwen3:1.7b` and `nomic-embed-text`). Earlier runs on the smaller set of 15: 15/15 on 2026-12-14 with the same models, and 15/15 on 2026-12-13 with `qwen2.5:7b` and `bge-m3` |
| 9/10 refusals for questions not in the document | `python -m scripts.run_eval` | Passes: 13/13 (same run). Earlier runs on the smaller set of 10: 10/10 |
| No crashes on 10 sample files across the four types | `tests/test_release.py` | Passes |
| No document text or prompts in the logs | `tests/test_release.py` | Passes |
| Indexing and first-token timing (PRD section 6) | Eval report, plus a 100-page PDF by hand | Passes the new targets (under 90 s to index, under 30 s to the first token): 71.5 s and 20 to 26 s on 2026-12-14. See PRD section 6 |
| Works with the network off | Turn off Wi-Fi, upload and ask | To run. With all non-local connections blocked in the app's Python process, upload and answers worked and nothing tried to connect out |
| New user gets a first answer within 2 minutes | Fresh clone, follow Setup | To run |
| DESIGN section 7 and PRD section 11 states | Tests plus a manual pass | Passes: checked by hand in a browser on 2026-12-14 with a stand-in for Ollama. "Took too long" and "model name not set" by tests only |

Exact codes and numbers: search puts passages that contain a rare code or number from the question first, such as "7090". Before this, "Which storage room has the access code 7090?" got "I couldn't find this" on a 100-page test PDF, because the embedding search alone didn't return the right page. Not yet rechecked with Ollama.

If `app.db` is damaged, the app shows a **Reset library** button. It moves the old database, index and files to `data/backup-<time>/` and starts an empty library, so you can upload the files again from there.

## Development

Every pull request to `main` runs `python scripts/check.py` on GitHub Actions (`.github/workflows/ci.yml`). Run it locally before you push, so the check passes on the first try.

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
| `faiss` | `IndexFlatL2`, `IDSelectorBatch`, `read_index`, `write_index` |
| `pypdf` | `PdfReader` |
| `docx2txt` | `process` |
| `langchain_text_splitters` | `RecursiveCharacterTextSplitter` |
| `langchain_ollama` | `ChatOllama`, `OllamaEmbeddings` |
| `langchain_core.embeddings` | `DeterministicFakeEmbedding` (tests) |
| `langchain_core.language_models.fake_chat_models` | `GenericFakeChatModel` (tests) |

`langchain-community` is not used. LangChain stopped maintaining it, so FAISS and the PDF and Word readers are called directly.

Project docs: PRD.md, DESIGN.md, ARCHITECTURE.md, DATABASE.md, API.md and AGENTS.md.
