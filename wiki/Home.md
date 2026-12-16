# Smart Document Assistant wiki

Smart Document Assistant lets you upload a document, ask about it in plain language, and get an answer that names the file and page it came from. You can open the passage behind each answer and check it yourself.

It runs on your own machine. The chat model and the embedding model come from [Ollama](https://ollama.com), the search index is FAISS, and the interface is Streamlit. Your documents and questions stay on your computer as long as you use local Ollama models.

It reads PDF, DOCX, TXT and MD files up to 50 MB each. PDFs are cited by page. The other three types have no pages, so answers cite the file name only.

## Where things stand

Upload, chat with sources, and the settings panel all work. On the 12-page eval handbook the app answered 15 of 15 questions with the right page and refused 10 of 10 questions the handbook doesn't cover (run on 2026-12-14). Two release checks are still open: a test with the network turned off, and timing a new user from a fresh clone to their first answer. [Evaluation and release checks](Evaluation-and-release-checks.md) has the full list.

## Pages

- [Getting started](Getting-started.md): install the app, pull models, ask a first question.
- [Running with Docker](Running-with-Docker.md): run the app in a container, with Ollama on your computer or in Docker.
- [Using the app](Using-the-app.md): uploading, picking documents, reading sources, settings, deleting.
- [Configuration](Configuration.md): every setting in `.env` and what it changes.
- [How it works](How-it-works.md): what happens when you upload a file and when you ask a question.
- [Data and storage](Data-and-storage.md): what the app keeps on disk, backups and recovery.
- [Troubleshooting](Troubleshooting.md): each error message and what to do about it.
- [Development](Development.md): project layout, checks, tests, CI and the rules for changes.
- [Evaluation and release checks](Evaluation-and-release-checks.md): how answer quality is measured and what is left before release.

The detailed specs live in the repository: `PRD.md` (what to build), `DESIGN.md` (screens and wording), `ARCHITECTURE.md`, `DATABASE.md` and `API.md`. If this wiki and those files disagree, the files win.
