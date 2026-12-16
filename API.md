# API.md: Smart Document Assistant

> No HTTP API in MVP. The "API" is the public function surface of `core/`, plus the external calls to Ollama. The UI only uses what's listed here.

## 1. Conventions

- All public functions have type hints and docstrings.
- Inputs validated at the start of each function.
- Errors are raised as exceptions from `core/errors.py`. No returning `None` to mean "failed".
- Long-running work reports progress through an optional `on_progress: Callable[[str, float], None]` callback (step name, progress within that step 0–1).
- No function in `core/` imports `streamlit`.

## 2. Internal API

### `core/config.py`
```text
get_settings() -> Settings
```
Reads `.env` / `st.secrets` once, cached. Fields match ARCHITECTURE.md §10.

### `core/providers.py`
```text
get_llm(settings, streaming: bool = True) -> BaseChatModel
get_embeddings(settings) -> Embeddings
embed_model_id(settings) -> str        # e.g. "ollama:<model>", ":latest" dropped
check_provider(settings) -> None       # raises ProviderUnavailableError
list_models(settings) -> list[str]     # pulled models, sorted, ":latest" dropped
                                       # raises ProviderUnavailableError
short_model_name(model: str) -> str    # "bge-m3:latest" -> "bge-m3"
provider_errors(settings)              # context manager, wrap every model call in it
```

### `core/loaders.py`
```text
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
load_file(path: Path) -> list[Document]   # raises UnsupportedFileError, NoTextError
    # PDF: one Document per page, metadata {"page": 1...}. Others: one Document, {"page": None}
    # damaged and password-protected files also raise NoTextError
    # so does a DOCX whose text parts unpack to more than MAX_DOCX_TEXT_BYTES (100 MB)
```

### `core/ingest.py`
```text
process_file(file_name: str, data: bytes, on_progress=None,
             settings: Settings | None = None,
             confidential: bool = False) -> DocumentRecord
    # raises UnsupportedFileError, FileTooLargeError, NoTextError,
    #        ProviderUnavailableError
    # returns existing record if hash already indexed (record.duplicate = True)
    # a failed record with the same hash is removed first: its vectors, rows and file
    # confidential=True tags a new record, and tags an existing duplicate too

reindex_all(on_progress=None, settings: Settings | None = None) -> int
    # number of docs re-indexed. A ready doc whose stored file is gone or can't be
    # read (NoTextError) is skipped, its vectors removed and it is marked failed with
    # "The original file is missing. Upload it again." or
    # "The original file can't be read. Upload it again."

needs_reindex(settings: Settings | None = None) -> bool
    # True if there are ready documents and the index is missing or was built
    # with another embedding model. The UI shows the "Re-index all" warning then.

upload_path(record: DocumentRecord) -> Path
    # where the original file is stored: data/uploads/{id}{ext}

cleanup_stuck() -> int
    # removes the files and vectors of documents left in "processing" by a crash
    # call once per app process, not per browser session
```
`settings=None` means `get_settings()`. The settings panel passes its own `Settings`. Same for `answer_question`.

### `core/registry.py`
```text
init_db() -> None      # also checks the file for damage
    # every function here raises RegistryUnreadableError if the database is damaged
list_documents() -> list[DocumentRecord]           # ordered by created_at desc
get_document(doc_id: str) -> DocumentRecord | None
find_by_hash(file_hash: str) -> DocumentRecord | None
create_document(file_name, file_ext, file_hash, file_size_bytes,
                embed_model, confidential=False) -> DocumentRecord  # status "processing"
mark_ready(doc_id, chunk_count, page_count) -> None
mark_failed(doc_id, message: str) -> None
    # both raise ValueError unless the status is "processing"
mark_file_missing(doc_id, message: str) -> None
    # "ready" -> "failed" during a re-index when the stored file is missing or
    # can't be read; raises ValueError unless "ready"
add_chunks(doc_id, chunk_rows) -> None             # rows: (chunk id, chunk index, page)
replace_chunks(doc_id, chunk_rows, embed_model) -> None    # after a re-index
get_chunk_ids(doc_id) -> list[str]
delete_document(doc_id) -> None
set_confidential(doc_id, confidential: bool) -> None
cleanup_stuck() -> int
```

### `core/vectorstore.py`
```text
load_index() -> VectorIndex | None      # converts an old index.pkl index on first load
add_chunks(chunks: list[Document], ids: list[str],
           settings: Settings | None = None,
           on_progress: Callable[[float], None] | None = None,
           replace: bool = False) -> None    # replace=True rebuilds the whole index
    # embeds in batches, then saves atomically. on_progress gets 0-1
    # raises EmbeddingMismatchError, ProviderUnavailableError
delete_chunks(ids: list[str]) -> None                        # unknown ids are ignored
get_retriever(doc_ids: list[str], k: int,
              settings: Settings | None = None) -> BaseRetriever
    # raises EmbeddingMismatchError if the model differs or the index is missing
    # chunks holding a rare code or number from the query come first, then by embedding
exact_matches(query: str, ranked: list[Chunk], k: int) -> list[Chunk]
    # chunks containing a word with a digit from the query that is in at most k chunks
document_texts(doc_ids: list[str]) -> list[str]   # text of every chunk of these documents
index_embed_model() -> str | None                            # from meta.json
```

### `core/terms.py`
```text
MissingTerm: { term: str, guesses: tuple[str, ...] }     # frozen dataclass

normal_word(word: str) -> str
    # lower case, no plural or possessive: "Heaters" -> "heater"
unknown_words(question: str, texts: list[str]) -> list[str]
    # words of the question found nowhere in the texts, common words skipped
    # "Warehouses" matches "Warehouse" and "Boxes" matches "Box", either way round
parse_names(reply: str, question: str) -> list[str]
    # one name per line from the model, NONE, bullets and made-up names dropped;
    # markdown (*, _, `), quotes and trailing punctuation stripped from each name
find_missing(names: list[str], unknown: list[str],
             texts: list[str]) -> MissingTerm | None
    # first name holding an unknown word, with its close names
close_names(name: str, texts: list[str]) -> tuple[str, ...]
    # up to 3 phrases of the same length from one line of the texts, similarity
    # >= 0.6 and within 0.1 of the best guess. Each guess is cut from the line
    # as written, so "E-7090" keeps its hyphen
```

### `core/docs.py`
```text
delete(doc_id: str) -> None   # removes vectors, rows, original file, in that order
    # raises ValueError for an unknown id. Waits for a running upload or re-index,
    # so a re-index can't bring the document back. A missing file is not an error.

delete_confidential() -> int  # deletes every confidential document, all three parts
    # returns the count. Untagged documents are never touched.

reset_library() -> None       # moves the old library to DATA_DIR/backup-<time>
    # does nothing if the registry can be read
```

### `core/confidential.py`
```text
password_set(settings) -> bool          # APP_PASSWORD is set, so documents can be tagged
visible_documents(documents, unlocked: bool) -> list[DocumentRecord]
    # drops confidential documents unless unlocked
has_confidential(documents) -> bool
idle_expired(last_activity: float, settings, now: float) -> bool
    # more than IDLE_LOCK_MINUTES since last_activity (time.monotonic values)

UnlockGuard(clock=time.monotonic)
    .try_unlock(password: str, settings) -> bool
        # hmac.compare_digest against APP_PASSWORD. Raises UnlockBlockedError
        # after UNLOCK_MAX_TRIES wrong ones in a row, for UNLOCK_LOCKOUT_MINUTES.
        # Raises ValueError if no password is set up. One guard per app process.

EndTimer(action)
    .touch(delay_s: float) -> None      # run action once after delay_s, restarting the wait
    .cancel() -> None
    # used to delete confidential documents when a closed tab never locks itself
```

### `core/qa.py`
```text
answer_question(
    question: str,
    history: list[ChatTurn],      # last 6 messages
    doc_ids: list[str],
    settings: Settings | None = None,
) -> AnswerStream

AnswerStream:
    tokens: Iterator[str]         # for st.write_stream
    sources: list[Source]         # available before streaming starts

Source: { doc_id, file_name, page, snippet (≤300 chars) }

name_not_found(missing: MissingTerm) -> str
    # 'I couldn't find "X" in the selected documents. Did you mean "Y"?'

is_not_found(answer: str) -> bool
    # True if the answer is a not-found reply, plain or naming a name.
    # A <think> block in front (Ollama before 0.9) is ignored.
    # The UI shows no sources then.
```
Raises: `ValueError` (empty question / no doc_ids), `EmbeddingMismatchError`, provider errors.

- `ChatTurn`, `Source` and `AnswerStream` are frozen dataclasses in `core/qa.py`.
- With history, the question is first rewritten into a standalone one (one extra model call), and that is what gets searched. The answer prompt gets the history and the user's original question.
- Before the search, names in the question (and in its rewrite) are checked against the documents with `core/terms.py`. A name that isn't there gets `name_not_found(...)` as the only token and no sources, and the documents aren't searched. This takes one extra model call, at temperature 0, only when some word of the question isn't in the documents.
- If no passage is found, `tokens` yields only "I couldn't find this in the selected documents." and the model is not called.
- Reading `tokens` raises `ProviderUnavailableError` if Ollama fails before the first token. After that, a failure ends the stream with "(answer cut off, try again)".

## 3. Data shapes

```text
DocumentRecord: id, file_name, file_ext, file_hash, file_size_bytes,
                page_count, chunk_count, embed_model, status,
                error_message, created_at, confidential (bool),
                duplicate (bool, not stored)

ChatTurn: { role: "user" | "assistant", content: str }
```

## 4. Error conventions

| Exception | When | UI copy (DESIGN.md §7) |
|---|---|---|
| `UnsupportedFileError` | Bad extension | "isn't supported…" |
| `FileTooLargeError` | Over MAX_FILE_MB | "is larger than 50 MB" |
| `NoTextError` | Empty extraction | "No readable text found…" |
| `ProviderUnavailableError` | Connection refused / timeout, not enough memory, model not pulled, model name not set | The exception's own message: "Can't reach Ollama…", "Ollama took too long…", "Ollama doesn't have enough free memory…", "Ollama doesn't have the model…", "Set … in your .env file." |
| `RegistryUnreadableError` | `app.db` is damaged | "Your document library can't be read…" |
| `EmbeddingMismatchError` | Settings model ≠ index model, or the index is missing | "Re-index to keep searching." |
| `UnlockBlockedError` | Too many wrong passwords for confidential documents. Carries `minutes_left` | "Too many wrong passwords. Try again in 15 minutes." |

## 5. External APIs

### Ollama
- Used for: local chat and embeddings.
- Accessed via `langchain-ollama` (`ChatOllama`, `OllamaEmbeddings`) only, from `providers.py`.
- Base URL: `OLLAMA_BASE_URL` (default `http://localhost:11434`).
- No auth. Models must be pulled first (`ollama pull <model>`).
- `check_provider()` calls the Ollama tags endpoint with `httpx` to confirm it's running and the models exist.

## 6. Webhooks

None.

## 7. Rate limiting

- Outbound: not needed, Ollama is local. Embedding of large files done in batches.
- Inbound: not needed for local single-user. If deployed, limit questions per session (e.g. 30/min) in `ui/state.py`.

## 8. Environment variables

`OLLAMA_BASE_URL`, `OLLAMA_CHAT_MODEL`, `OLLAMA_EMBED_MODEL`, `CHUNK_SIZE`, `CHUNK_OVERLAP`, `TOP_K`, `TEMPERATURE`, `MAX_FILE_MB`, `DATA_DIR`, optional `APP_PASSWORD`, `UNLOCK_MAX_TRIES`, `UNLOCK_LOCKOUT_MINUTES`, `IDLE_LOCK_MINUTES`, `DELETE_CONFIDENTIAL_ON_END`.

## 9. Privacy and failure handling

- Never log document text, prompts or secrets. Log doc ids, sizes, timings, error types.
- If embedding fails halfway through a file, nothing is written to the live index and the document is marked `failed`.
- If the LLM fails mid-stream, keep what streamed, add "(answer cut off, try again)" and show sources anyway.

## 10. Future HTTP API (v2, not built now)

If needed, wrap `core/` with FastAPI:

| Method | Path | Maps to |
|---|---|---|
| POST | `/documents` | `ingest.process_file` |
| GET | `/documents` | `registry.list_documents` |
| DELETE | `/documents/{id}` | `docs.delete` |
| POST | `/ask` (SSE stream) | `qa.answer_question` |
