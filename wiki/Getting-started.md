# Getting started

You need Python 3.12 or newer and Ollama. Python 3.12 is a hard minimum, because the pinned numpy version won't install on anything older.

## Install

The commands below are for PowerShell. Run them from the project folder.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
Copy-Item .env.example .env
```

On macOS or Linux, activate with `source .venv/bin/activate` and copy the file with `cp .env.example .env`.

## Pull the models

The app needs two Ollama models: one to chat and one to turn text into embeddings for search. These two meet the speed and quality targets on a 16 GB laptop:

```powershell
ollama pull qwen3:1.7b
ollama pull nomic-embed-text
```

Then put their names in `.env`:

```
OLLAMA_CHAT_MODEL=qwen3:1.7b
OLLAMA_EMBED_MODEL=nomic-embed-text
```

Bigger models such as `qwen2.5:7b` also work, but they need more free memory and take much longer to answer. On the same laptop, `qwen2.5:7b` took 47 to 73 seconds to start an answer, against 20 to 26 seconds for `qwen3:1.7b`. Run `ollama list` to see what you already have.

## Start the app

```powershell
streamlit run app.py
```

Streamlit opens the app in your browser. Make sure Ollama is running first. If it isn't, the app says "Can't reach Ollama at localhost:11434. Start it with `ollama serve`."

To run it in Docker instead, see [Running with Docker](Running-with-Docker.md).

## Ask your first question

1. Drop a file into the upload box in the sidebar. The status box steps through Reading, Splitting and Embedding, then the file shows up in the Documents list, already ticked.
2. Type a question in the box at the bottom of the page.
3. The answer streams in. Under it, open "Sources" to see each passage it used, with the file name and page.

A 100-page text PDF took 71.5 seconds to index with `nomic-embed-text` on a 16 GB laptop.

On a phone or narrow window, Streamlit hides the sidebar. Tap › at the top left to open it and upload.

Next: [Using the app](Using-the-app.md).
