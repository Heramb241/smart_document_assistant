# Configuration

Settings come from the `.env` file in the project folder. `.env.example` has every option, so copy it and edit the copy. Never commit `.env`; it's in `.gitignore`.

| Variable | Default | What it does |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Where Ollama is running |
| `OLLAMA_CHAT_MODEL` | none | The model that writes answers. Required |
| `OLLAMA_EMBED_MODEL` | none | The model that embeds text for search. Required |
| `CHUNK_SIZE` | `1000` | Characters per chunk when a document is split |
| `CHUNK_OVERLAP` | `150` | Characters shared by neighbouring chunks |
| `TOP_K` | `4` | Passages used for each answer |
| `TEMPERATURE` | `0.1` | Kept low so answers stick to the facts |
| `MAX_FILE_MB` | `50` | Largest file you can upload |
| `DATA_DIR` | `./data` | Where the library, index and uploaded files are kept |

`API.md` also lists an optional `APP_PASSWORD` for a password gate if the app is ever shared with a team. The current code doesn't read it: the app is single-user with no login.

If either model name is empty, the app stops with "Set OLLAMA_CHAT_MODEL in your .env file." (or the embedding variable).

## Things to keep in step

If you change `MAX_FILE_MB`, change `maxUploadSize` in `.streamlit/config.toml` to match. Streamlit enforces its own upload limit before the app sees the file.

If you change `OLLAMA_EMBED_MODEL`, the existing index no longer matches. The app will ask you to re-index, see [Using the app](Using-the-app.md#changing-the-embedding-model).

`CHUNK_SIZE` and `CHUNK_OVERLAP` only apply to files indexed after the change. Use "Re-index all" to apply them to older documents.

## Settings panel or `.env`

The settings panel in the sidebar changes the models, top-k and temperature for your current browser tab only. To change the defaults for every session, edit `.env` and restart the app.

## Privacy

Nothing leaves your machine as long as `OLLAMA_BASE_URL` points to this computer and you use local models. If you point it at Ollama on another machine, your document text and questions go to that machine.

## Theme

`.streamlit/config.toml` sets a muted blue accent (`#2F5D8A`) on white, with a light grey sidebar. Streamlit's own dark mode works with it.
