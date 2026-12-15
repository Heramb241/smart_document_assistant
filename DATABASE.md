# DATABASE.md: Smart Document Assistant

> Two stores: SQLite for document metadata, FAISS for vectors. Only store what the user journeys need.

## 1. Technology

| Store | Tech | Location |
|---|---|---|
| Document registry | SQLite 3 (Python stdlib) | `data/app.db` |
| Vector index | FAISS (`faiss-cpu`, wrapped by `core/vectorstore.py`) | `data/index/index.faiss` + `data/index/chunks.json` |
| Original files | Filesystem | `data/uploads/{doc_id}{ext}` |
| Index metadata | JSON | `data/index/meta.json` |

Chat history lives only in `st.session_state` (not persisted in MVP).

## 2. SQLite schema

### Table: `documents`

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | TEXT | PRIMARY KEY | UUID4 |
| `file_name` | TEXT | NOT NULL | Original name, display only |
| `file_ext` | TEXT | NOT NULL, CHECK in ('.pdf','.docx','.txt','.md') | |
| `file_hash` | TEXT | NOT NULL, UNIQUE | SHA-256 of bytes, for duplicate detection |
| `file_size_bytes` | INTEGER | NOT NULL, CHECK > 0 | |
| `page_count` | INTEGER | NULL | NULL for non-paged formats |
| `chunk_count` | INTEGER | NOT NULL DEFAULT 0 | |
| `embed_model` | TEXT | NOT NULL | e.g. provider:model, used to detect mismatch |
| `status` | TEXT | NOT NULL, CHECK in ('processing','ready','failed') | |
| `error_message` | TEXT | NULL | Short, user-safe text |
| `created_at` | TEXT | NOT NULL | ISO 8601 UTC |
| `confidential` | INTEGER | NOT NULL DEFAULT 0, CHECK in (0, 1) | 1 means the user tagged it confidential. Hidden until unlocked with `APP_PASSWORD`. Added by `_migrate_2` |

### Table: `chunks`

Needed so we can delete a document's vectors exactly.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | TEXT | PRIMARY KEY | Same id as the chunk's `id` in `data/index/chunks.json` |
| `document_id` | TEXT | NOT NULL, FK → documents.id ON DELETE CASCADE | |
| `chunk_index` | INTEGER | NOT NULL | Order within the document |
| `page` | INTEGER | NULL | |

`UNIQUE(document_id, chunk_index)`

Chunk text itself is **not** duplicated in SQLite. It already lives in `data/index/chunks.json`.

### Pragmas
- `PRAGMA foreign_keys = ON;` on every connection
- `PRAGMA journal_mode = WAL;` for safe writes while Streamlit reruns

## 3. Relationships

```
documents 1 ──── * chunks
    │                 │
    │                 └── id ═══ chunks.json id (1:1)
    └── id ═══ data/uploads/{id}{ext}
```

## 4. FAISS vector store

- One index for all documents.
- `index.faiss`: a flat L2 index (`IndexFlatL2`). Row n is the n-th entry of `chunks.json`.
- `chunks.json`: a list of `{ "id", "text", "metadata" }`, in row order:
  - `id`: chunk id, same as `chunks.id` in SQLite
  - `text`: chunk text
  - `metadata`: `{ "doc_id", "source" (file name), "page", "chunk_index" }`
- `meta.json`: `{ "embed_model": "ollama:<model>", "dimension": <int>, "updated_at": "<iso>" }`
- Search runs over every row, then keeps the rows whose `doc_id` is selected, nearest first, up to k.
- **Migration:** before this format the index was written by LangChain's FAISS wrapper as `index.faiss` + `index.pkl`. `load_index()` finds a folder without `chunks.json`, reads the old pickle with an unpickler that only allows LangChain `Document` objects, and saves the index again in the new format (same vectors, same order). Nothing needs re-embedding.

## 5. Indexes (SQLite)

Based on real queries:

| Query | Index |
|---|---|
| Duplicate check by hash on upload | UNIQUE on `file_hash` (already an index) |
| List library ordered by date | `CREATE INDEX idx_documents_created ON documents(created_at DESC);` |
| Get chunk ids for delete | `CREATE INDEX idx_chunks_document ON chunks(document_id);` |

That's all. Table sizes are small.

## 6. Validation rules

- Extension and size checked in code before insert (DB CHECK is the backstop).
- `status` transitions only: `processing → ready` or `processing → failed`, plus `ready → failed` when a re-index finds the stored file missing.
- On app start, any rows stuck in `processing` (app crashed mid-upload) are marked `failed`, and their orphan vectors/files cleaned up.

## 7. Ownership and authorization

Single user in MVP, so no ownership column. **v2:** add `owner_id TEXT NOT NULL` to `documents`, filter every query by it, and keep one FAISS index per user.

Row-level security: not applicable to SQLite. Enforced in `registry.py` when multi-user arrives.

## 8. Sensitive data

- Documents may contain private data. Everything stays on local disk in `data/`, which is gitignored.
- No API keys in the DB.
- `error_message` stores short user-safe text only, never raw provider responses.
- Deleting a document removes: the SQLite rows, the FAISS vectors, and the original file.
- Documents with `confidential = 1` are hidden in the app until the password is entered. Their files, vectors and rows are still plain on disk, so encrypt the drive (for example with BitLocker) if that matters. With `DELETE_CONFIDENTIAL_ON_END=true` they are deleted when they lock, when nobody has used them for `IDLE_LOCK_MINUTES`, and on the next app start.

## 9. Migrations and seed

- Schema created by `registry.init_db()` with `CREATE TABLE IF NOT EXISTS`.
- Track version with `PRAGMA user_version`. Each schema change gets a numbered function in `registry.py` (`_migrate_1`, `_migrate_2`…). Run on startup.
- `_migrate_1` creates the tables (version 1). `_migrate_2` adds `documents.confidential`, so documents from before come through untagged (version 2).
- No seed data in the app. Test fixtures live in `tests/fixtures/`.

## 10. Backup and recovery

- Back up = copy the whole `data/` folder while the app is stopped.
- If the FAISS index is lost or corrupt but `data/uploads/` and `app.db` survive, run **Re-index all** to rebuild it.
- If `app.db` is damaged, the app offers **Reset library**. It moves the database, index and uploads to `data/backup-<time>/` and starts an empty library. Nothing is deleted, so remove that folder by hand when you no longer need it.
- Index writes go to `data/index_tmp/` and are swapped in after success, so a crash leaves the previous index intact. During the swap the previous index sits in `data/index_old/`, and the app restores it if the swap didn't finish.
