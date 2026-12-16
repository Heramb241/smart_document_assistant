# Running with Docker

You can run the app in a container instead of a Python virtual environment. The setup follows [Streamlit's Docker guide](https://docs.streamlit.io/deploy/tutorials/docker). You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) on Windows or macOS, or Docker Engine with Compose on Linux.

## Start it

From the project folder:

```powershell
Copy-Item .env.example .env
docker compose up -d --build
```

Set `OLLAMA_CHAT_MODEL` and `OLLAMA_EMBED_MODEL` in `.env` first, the same as in [Getting started](Getting-started.md). Then open http://localhost:8501.

| Task | Command |
|---|---|
| Start, or rebuild after a code change | `docker compose up -d --build` |
| See the log | `docker compose logs -f app` |
| Stop | `docker compose down` |
| Stop and delete all documents | `docker compose down -v` |

The container runs as a normal user, not root, and Docker checks `/_stcore/health` every 30 seconds. `docker compose ps` shows `healthy` once the app is up.

## Reaching Ollama

Inside the container, `localhost` means the container itself, not your computer. So `OLLAMA_BASE_URL` from `.env` is not used in Docker. `compose.yaml` sets it instead.

**Ollama on your computer (the default).** The container reaches it at `http://host.docker.internal:11434`. This works as it is with Docker Desktop on Windows and macOS. On Linux, Ollama only listens on 127.0.0.1 by default, so the container can't reach it. Use the Ollama container below instead.

**Ollama in a container.** For a machine without Ollama installed:

1. Add `DOCKER_OLLAMA_URL=http://ollama:11434` to `.env`.
2. Run `docker compose --profile ollama up -d --build`.
3. Pull the models into it, for example `docker compose exec ollama ollama pull qwen3:1.7b` and `docker compose exec ollama ollama pull nomic-embed-text`.

The models are kept in the `ollama-models` volume, so you only pull them once. Ollama's port isn't published, so only the app can reach it.

## Who can open it

`compose.yaml` publishes the port on `127.0.0.1:8501`, so only your computer can open the app, the same as when you run it with `streamlit run`. Inside the container Streamlit has to listen on `0.0.0.0`, because otherwise Docker can't forward the port to it.

The `allowedHosts` list in `.streamlit/config.toml` still applies. Open the app as `localhost` or `127.0.0.1`. Any other name is refused, which stops a web page from reaching the app by pointing its own domain at your computer.

## Your documents

In Docker the library, index and uploaded files are stored in the `app-data` volume, mounted at `/app/data`, not in the project's `data/` folder. They stay when you stop, restart or rebuild the container. `docker compose down -v` deletes the volume and every document in it.

## Password and secrets

`.dockerignore` keeps `.env`, `.streamlit/secrets.toml` and `data/` out of the image, so the image never holds a password or a document. Compose passes `.env` to the container when it starts.

That means `.streamlit/secrets.toml` isn't read in Docker. Put `APP_PASSWORD` in `.env` instead, then run `docker compose up -d` again.

## If it doesn't work

- **"Can't reach Ollama at host.docker.internal:11434. Start it with `ollama serve`."** Ollama isn't running on your computer, or you're on Linux. Start Ollama, or use the Ollama container above.
- **The page loads but stays blank or keeps reconnecting.** You opened it with a name other than `localhost` or `127.0.0.1`, such as your computer's network name. Use http://localhost:8501.
- **Port 8501 is already in use.** A copy started with `streamlit run` is still running. Stop it, or change the left-hand port in `compose.yaml`, for example `"127.0.0.1:8502:8501"`.
