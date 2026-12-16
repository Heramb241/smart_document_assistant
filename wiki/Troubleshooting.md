# Troubleshooting

Each message below is exactly what the app shows, followed by what usually causes it.

## Ollama

### "Can't reach Ollama at localhost:11434. Start it with `ollama serve`."
Ollama isn't running, or `OLLAMA_BASE_URL` in `.env` points somewhere else. Start Ollama and reload the page. In Docker the address is `host.docker.internal:11434` or `ollama:11434` instead. See [Running with Docker](Running-with-Docker.md#if-it-doesnt-work).

### "Ollama doesn't have the model bge-m3. Pull it with `ollama pull bge-m3`."
The model named in `.env` or the settings panel hasn't been downloaded. Run the command from the message. `ollama list` shows what you have.

### "Set OLLAMA_CHAT_MODEL in your .env file."
A model name is empty. Fill in `OLLAMA_CHAT_MODEL` or `OLLAMA_EMBED_MODEL` in `.env` and restart the app.

### "Ollama doesn't have enough free memory to run the model. Close other apps or use a smaller model."
The model is too big for the memory you have free right now. `qwen3:1.7b` runs on a 16 GB laptop; 7B models need noticeably more.

### "Ollama took too long to answer. Try again or use a smaller model."
A call ran past the 300-second limit. This happens most often the first time a model loads, or with a big model on a CPU. Try again, or switch to a smaller model in the settings.

### "(answer cut off, try again)" at the end of an answer
Ollama failed partway through. You keep the part that arrived and the sources. Ask again.

## Uploads

### "file.xlsx isn't supported. Use PDF, DOCX, TXT or MD."
Convert the file to one of those four types first.

### "report.pdf is larger than 50 MB."
Split the file, or raise `MAX_FILE_MB` in `.env` and `maxUploadSize` in `.streamlit/config.toml` together.

### "No readable text found in scan.pdf. Scanned PDFs aren't supported yet."
The PDF is a scan with no text layer, or it's damaged or password-protected. Run it through OCR software, or remove the password, then upload it again.

### A document shows "Failed" in the library
Indexing stopped partway, often because Ollama went away. Delete it and upload it again. Your other documents aren't affected.

## Questions and answers

### "Select at least one document to search."
Every document is unticked. Tick at least one in the library.

### "I couldn't find this in the selected documents."
The search didn't find passages that answer the question. Check that the right documents are ticked, then try the wording the document itself uses. If the document really doesn't cover it, this is the correct reply.

### I couldn't find "Some Name" in the selected documents. Did you mean ...?
A name in your question doesn't appear in the ticked documents. Check the spelling against the suggestions. The check ignores case and plurals but treats other spellings as different names, on purpose.

### "Your documents were indexed with a different embedding model. Re-index to keep searching."
The embedding model in your settings isn't the one the index was built with. Click "Re-index all", or switch back to the old model.

### The answer misses something you know is in the document
The app only sends 4 passages per question by default. Raising top-k in the settings sends more, which can help with questions whose answer is spread over several places.

## The library

### "Your document library can't be read. Reset it to start with an empty library. Your old files are kept in a backup folder inside the data folder."
`data/app.db` is damaged. "Reset library" moves the old library to `data/backup-<time>/` and starts fresh. Your original files are in the `uploads` folder inside that backup.

### "Something went wrong. Try again."
An error the app didn't expect. The full traceback is printed in the terminal where you ran `streamlit run app.py`. Please open an issue with it, after checking that it doesn't contain any text from your documents.
