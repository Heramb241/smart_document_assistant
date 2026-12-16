# PRD.md: Smart Document Assistant

> Source of truth for what we are building. If code and this file disagree, this file wins until it is updated on purpose.

## 1. Summary

**One line:** Chat with any document and get instant, context-aware answers.

**Problem:** Finding information in long PDFs and documents is slow and painful. People scroll, Ctrl+F for keywords that don't match the wording in the document, and still miss the answer.

**Value proposition:** Upload a document, ask a question in plain language, get an answer grounded in that document with the page and passage it came from. Saves hours of manual reading.

**Tools (given):** LangChain, Ollama (local), FAISS, Streamlit.

## 2. Target users

| User | Need |
|---|---|
| Team member (primary) | Pull facts out of reports, contracts, manuals, policies without reading everything |
| Student / researcher | Ask questions across papers and long readings |
| Privacy-sensitive user | Run fully local with Ollama so documents never leave the machine |

## 3. Core user journeys

1. **First question:** Open app → upload a PDF → see "Processing…" → see "Ready, 42 pages indexed" → type a question → get an answer with source citations (file name + page) → expand a citation to read the exact passage.
2. **Follow-up:** Ask "what about the second option?" → the assistant uses chat history to understand "second option".
3. **Multiple documents:** Upload 3 files → ask a question → answer may cite more than one file.
4. **Not in the document:** Ask something the document doesn't cover → assistant says it couldn't find it in the uploaded documents instead of making something up.
5. **Come back later:** Reopen the app → previously processed documents are still listed and can be queried without re-uploading.
6. **Switch models:** Pick a different Ollama model in settings → app keeps working (documents re-indexed if embedding model changes).

## 4. User stories

- As a user, I can upload PDF, DOCX, TXT and MD files so I can query the formats I actually have.
- As a user, I see progress while a file is processed so I know it's working.
- As a user, I can ask questions in a chat box and see the conversation history.
- As a user, every answer shows its sources (file + page) so I can trust and verify it.
- As a user, I can pick which uploaded documents to search (all or a subset).
- As a user, I can delete a document and its data.
- As a user, I can clear the chat.
- As a user, I can choose the Ollama models in a settings panel.

## 5. Functional requirements

### 5.1 Document ingestion
- FR-1: Accept PDF, DOCX, TXT, MD. Reject other types with a clear message.
- FR-2: Max file size: 50 MB per file (configurable). **[Assumption]**
- FR-3: Extract text with page numbers (PDF). Other types have no page and are cited by file name only.
- FR-4: Split text into overlapping chunks (default ~1000 characters, ~150 overlap; configurable).
- FR-5: Create embeddings and store them in a FAISS index on disk.
- FR-6: Detect duplicate uploads by file hash and skip re-processing.
- FR-7: Scanned PDFs with no text layer: show "No readable text found. OCR is not supported in MVP."

### 5.2 Question answering
- FR-8: Retrieve top-k relevant chunks (default k=4) from selected documents.
- FR-9: Send retrieved chunks + question + short chat history to the LLM with a prompt that says: answer only from the context, say so if the answer isn't there.
- FR-10: Stream the answer token by token in the UI.
- FR-11: Show sources under each answer: file name, page, and an expandable snippet.
- FR-12: Rewrite follow-up questions into standalone questions using chat history before retrieval.
- FR-12a: Only answer about a name (person, company, product, named thing) when that name is in the selected documents. Letter case doesn't matter, and plural or possessive forms count ("Industrial Heater" matches "Industrial Heaters"). A different spelling gets no answer: the reply names what was missing and suggests up to three close names from the documents. The same question gets the same reply every time in a chat. (Issue #22)

### 5.3 Library and settings
- FR-13: Sidebar list of processed documents with name, pages, chunk count, date added.
- FR-14: Delete a document (removes its vectors and metadata).
- FR-15: Settings: chat model, embedding model, top-k, temperature.
- FR-16: Warn when the embedding model changes that documents must be re-indexed, and offer a "Re-index all" button.
- FR-17: Tag a document as confidential, at upload or later. Tagged documents stay hidden from the library, search and chat until the user enters the password. Removing a tag needs the password first. Without a password set up, nothing can be tagged. (Issue #25)
- FR-18: Block unlocking for 15 minutes after 5 wrong passwords in a row. Lock confidential documents again after 15 minutes without activity. Optionally delete them when the session ends (off by default). None of this runs when no document is tagged. (Issue #25)

## 6. Non-functional requirements

| Area | Requirement |
|---|---|
| Speed | First token of an answer in under 30 s for a 100-page doc on a 16 GB laptop CPU, once the model is loaded (excluding first-time indexing). Measured on 2026-12-14 with `qwen3:1.7b` and `nomic-embed-text`: 20 to 26 s for a 100-page PDF, 11 to 18 s for the 12-page eval handbook. The old target of 3 s was written for OpenAI; `qwen2.5:7b` took 47 to 73 s. |
| Indexing | 100-page text PDF indexed in under 90 s on the same laptop. Measured on 2026-12-14 with `nomic-embed-text`: 71.5 s for 100 pages (300 chunks). The old target of 60 s was written for OpenAI; `bge-m3` took 367 s (434 chunks). |
| Privacy | No document content leaves the machine |
| Reliability | A failed upload never corrupts the existing index |
| Security | Secrets only in `.env` / Streamlit secrets, never in code, logs or UI. The app only listens on localhost |
| Usability | Works on a laptop screen and a tablet width |

## 7. Pages / screens

Single-page Streamlit app:

1. **Sidebar:** upload area, document library (checkboxes to select scope, delete button), settings expander.
2. **Main area:** chat history, chat input at the bottom, sources under each answer.
3. **Empty state:** first launch, no documents, short "Upload a document to start" message.

## 8. Roles and permissions

**MVP: single user, running locally.** No login, and the app only listens on localhost. Documents tagged confidential need a password to show (see ARCHITECTURE.md §6). If you plan to deploy for a team, gate the whole app with the same password or add per-user libraries in v2.

## 9. Data requirements

- Uploaded original files (kept so documents can be re-indexed)
- Text chunks with metadata (doc id, page, chunk index)
- FAISS vector index
- Document registry (name, hash, pages, chunks, embedding model, created date)
- Chat history: in session only for MVP (not persisted)

Details in DATABASE.md.

## 10. Integrations

- Ollama: local chat + embeddings via HTTP on `localhost:11434`

## 11. States

| Where | Loading | Empty | Error |
|---|---|---|---|
| Upload | Progress bar with step (Reading → Splitting → Embedding) | "Drop a PDF, DOCX, TXT or MD file" | Unsupported type, too large, no text found, embedding API failed |
| Library | n/a | "No documents yet" | Registry unreadable → offer reset |
| Chat | Streaming answer, "Searching documents…" spinner | "Ask anything about your documents" | Ollama unreachable, no docs selected |

## 12. MVP scope

**In:** everything in §5, local run, Ollama.

**Out of scope (v2+):**
- User accounts and multi-user libraries
- OCR for scanned PDFs
- Persisted chat history / export
- Web URLs, Google Drive, Notion sources
- Tables and images understanding
- Hybrid search (BM25 + vector), rerankers
- Cloud LLM providers such as OpenAI
- Cloud deployment (running locally in Docker is supported, see README)

## 13. Success criteria

- 9 out of 10 test questions on a known document answered correctly with correct page citation
- "Not in document" questions answered with a refusal, not a made-up answer, in 9 out of 10 tests
- No crashes on the 4 supported file types across 10 sample files
- A new user gets their first answer within 2 minutes of opening the app

## 14. Assumptions and decisions needing your approval

1. **[Approved]** Local single-user MVP, no login.
2. **[Changed]** Ollama is the only provider (free, local). OpenAI removed.
3. **[Changed]** 50 MB file limit.
4. **[Approved]** Chat history not saved between sessions.
5. **[Approved]** Model names set in `.env` at setup.