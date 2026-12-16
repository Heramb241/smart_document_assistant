# Configuration

Settings come from the `.env` file in the project folder. `.env.example` has every option, so copy it and edit the copy. Never commit `.env`; it's in `.gitignore`.

| Variable | Default | What it does |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Where Ollama is running. Not used in Docker, see below |
| `OLLAMA_CHAT_MODEL` | none | The model that writes answers. Required |
| `OLLAMA_EMBED_MODEL` | none | The model that embeds text for search. Required |
| `CHUNK_SIZE` | `1000` | Characters per chunk when a document is split |
| `CHUNK_OVERLAP` | `150` | Characters shared by neighbouring chunks |
| `TOP_K` | `4` | Passages used for each answer |
| `TEMPERATURE` | `0.1` | Kept low so answers stick to the facts |
| `MAX_FILE_MB` | `50` | Largest file you can upload |
| `DATA_DIR` | `./data` | Where the library, index and uploaded files are kept |
| `APP_PASSWORD` | none | Unlocks confidential documents. Nothing can be tagged confidential until it's set. Only spaces counts as not set. Better kept in `.streamlit/secrets.toml` |
| `UNLOCK_MAX_TRIES` | `5` | Wrong passwords in a row before unlocking is blocked |
| `UNLOCK_LOCKOUT_MINUTES` | `15` | How long unlocking stays blocked |
| `IDLE_LOCK_MINUTES` | `15` | Minutes without activity before confidential documents lock again |
| `DELETE_CONFIDENTIAL_ON_END` | `false` | Delete confidential documents when they lock, after `IDLE_LOCK_MINUTES` unused, and on the next app start |

## The password

Set `APP_PASSWORD` in `.streamlit/secrets.toml` (gitignored), or in `.env`, then restart the app:

```toml
APP_PASSWORD = "pick a long password"
```

It only guards documents you tag as confidential, see [Using the app](Using-the-app.md#confidential-documents). The app never logs it, shows it or writes it to the data folder. There's no login for the app itself.

If either model name is empty, the app stops with "Set OLLAMA_CHAT_MODEL in your .env file." (or the embedding variable).

## Things to keep in step

If you change `MAX_FILE_MB`, change `maxUploadSize` in `.streamlit/config.toml` to match. Streamlit enforces its own upload limit before the app sees the file.

If you change `OLLAMA_EMBED_MODEL`, the existing index no longer matches. The app will ask you to re-index, see [Using the app](Using-the-app.md#changing-the-embedding-model).

`CHUNK_SIZE` and `CHUNK_OVERLAP` only apply to files indexed after the change. Use "Re-index all" to apply them to older documents.

## Settings panel or `.env`

The settings panel in the sidebar changes the models, top-k and temperature for your current browser tab only. To change the defaults for every session, edit `.env` and restart the app.

## Privacy

`.streamlit/config.toml` sets `server.address = "localhost"`, so the app only opens on this computer. Other devices on your network can't reach it.

In Docker, `compose.yaml` sets `OLLAMA_BASE_URL` and `DATA_DIR` itself and publishes the app on `127.0.0.1` only. `APP_PASSWORD` has to go in `.env`, because `.streamlit/secrets.toml` isn't copied into the container. See [Running with Docker](Running-with-Docker.md).

Nothing leaves your machine as long as `OLLAMA_BASE_URL` points to this computer and you use local models. If you point it at Ollama on another machine, your document text and questions go to that machine.

## Theme

`.streamlit/config.toml` sets a muted blue accent (`#2F5D8A`) on white, with a light grey sidebar. Streamlit's own dark mode works with it.
