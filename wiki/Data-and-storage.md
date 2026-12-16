# Data and storage

Everything the app keeps is in the data folder, `./data` by default (set by `DATA_DIR`). The folder is in `.gitignore`, so your documents never end up in the repository.

```
data/
├── app.db            SQLite: the document list and chunk ids
├── uploads/          your original files, named <doc_id><ext>
└── index/
    ├── index.faiss   the vectors
    ├── chunks.json   chunk text and metadata, in the same order as the vectors
    └── meta.json     which embedding model built the index
```

In Docker, the same files live in the `app-data` volume at `/app/data` instead. See [Running with Docker](Running-with-Docker.md).

Chat history isn't stored. It lives in the browser session and is gone when you close the tab.

## The database

`app.db` has two tables.

`documents` has one row per file: its original name, extension, SHA-256 hash, size, page count (empty for non-PDF files), chunk count, the embedding model used, status (`processing`, `ready` or `failed`), a short error message, when it was added, and whether it's tagged confidential. The hash is unique, which is how duplicate uploads are caught.

`chunks` has one row per chunk: its id, document id, position and page. The id matches the chunk's id in `chunks.json`. These rows exist so a delete can remove exactly the right vectors. Chunk text isn't stored in the database, only in `chunks.json`.

The schema version is tracked with `PRAGMA user_version`, and each change gets a numbered migration function in `core/registry.py`. Column details are in `DATABASE.md`.

## The index

There's one FAISS index for all documents. Row n of `index.faiss` matches entry n of `chunks.json`. Search runs over every row and then keeps only rows from the documents you ticked.

`meta.json` records the embedding model. If your current setting doesn't match it, search is blocked until you re-index, because vectors from two models can't be mixed.

Older versions saved the index as `index.faiss` plus `index.pkl` (a Python pickle). The app converts that format the first time it loads it, keeping the same vectors, so nothing needs re-embedding. It reads the old pickle with a restricted loader that accepts only LangChain `Document` objects. The app only ever loads an index from its own data folder, never from an upload.

## Safe writes

Index writes go to `data/index_tmp/` first. During the swap, the previous index sits in `data/index_old/`, and if the swap was interrupted the app puts it back. A crash in the middle of an upload leaves the old index as it was.

If the app stops while a file is still `processing`, the next start marks it `failed` and cleans up its file and any vectors.

## Backup

Stop the app, then copy the whole `data/` folder.

## Recovery

If the index is lost but `uploads/` and `app.db` are fine, the app shows the re-index warning above the chat. Click "Re-index all" to rebuild the index from the stored files.

If `app.db` is damaged, the app shows only this: "Your document library can't be read. Reset it to start with an empty library. Your old files are kept in a backup folder inside the data folder." and a "Reset library" button. Resetting moves the old database, index and uploads to `data/backup-<time>/` and starts an empty library. Nothing is deleted. You can upload your files again from the backup folder, then remove it by hand when you no longer need it.

## Privacy

The data folder can hold private documents, so treat it like the documents themselves. Documents tagged confidential are only hidden inside the app. Their files, vectors and rows sit in the data folder like any other, so use drive encryption if that matters. The app never writes API keys there and never logs document text or prompts. Logs only carry ids, sizes, timings and error types.
