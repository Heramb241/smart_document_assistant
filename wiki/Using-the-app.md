# Using the app

The page has two parts. The sidebar holds, from top to bottom, the upload box, your document library and the settings. The main area is the chat.

## Uploading documents

Drop one or more PDF, DOCX, TXT or MD files into the upload box. Each file is processed as soon as you drop it, and a status box shows which step it's on.

A few things can stop a file:

- Another file type, such as `.xlsx`, is refused: "file.xlsx isn't supported. Use PDF, DOCX, TXT or MD."
- Files over 50 MB are refused. The limit can be changed, see [Configuration](Configuration.md).
- A scanned PDF with no text layer gets "No readable text found in scan.pdf. Scanned PDFs aren't supported yet." The app has no OCR. Damaged and password-protected files get the same message.

If you upload a file that's already in the library (same bytes, even under another name), the app spots it by its hash and doesn't index it again.

A failed upload never touches the documents you already have. The app writes the new index to a temporary folder and only swaps it in when everything worked.

## Choosing what to search

Each document in the library has a checkbox, with its page count, number of chunks and the date you added it. A file that failed to index shows "Failed" and the reason instead. Only ticked documents are searched. Untick a document to leave it out of the next question. With nothing ticked, the app says "Select at least one document to search."

## Asking questions

Type in the chat box at the bottom. You'll see "Searching documents…" while it looks, then the answer appears word by word.

You can ask follow-ups such as "what about the second option?". The app uses the last 6 messages of the chat to rewrite your follow-up into a full question before it searches, so it knows what "the second option" means.

If the ticked documents don't hold the answer, the reply is "I couldn't find this in the selected documents."

The same goes for names. If you ask about a person, company or product that doesn't appear in your documents, the app doesn't search at all. It tells you which name it couldn't find and suggests up to three close names that are in the documents, for example: I couldn't find "Industrial Warmer" in the selected documents. Did you mean "Industrial Heaters"? Letter case doesn't matter, and plural and possessive forms count as the same name. A different spelling does not. [How it works](How-it-works.md#the-name-check) explains why.

## Reading sources

Every answer has a "Sources" section underneath. Open it to see each passage the answer was built from: the file name, the page for PDFs, and up to 300 characters of the passage. "Not found" replies have no sources.

Links and images in answers and snippets are shown as plain text, and web and email addresses aren't clickable. This stops a document from slipping in a link that sends your text to another site. One side effect: if you copy an address out of an answer, it contains an invisible character, so retype it before you use it.

To start a fresh conversation, click "Clear chat" (it shows up once there's something to clear). The chat isn't saved between sessions anyway. Closing the tab clears it.

## Settings

Open "Settings" at the bottom of the sidebar. You can change:

- the chat model
- the embedding model
- top-k, the number of passages each answer uses
- the temperature

The model lists show what Ollama has pulled, and you can also type a name. Changes apply right away to your browser tab, with no restart. They don't change `.env`, so the next session starts from the `.env` values again. If you pick a model that isn't pulled, the panel tells you the `ollama pull` command to run.

### Changing the embedding model

Documents can only be searched with the embedding model they were indexed with, because embeddings from two models can't be compared. When you switch, the app shows "Your documents were indexed with a different embedding model. Re-index to keep searching." and a "Re-index all" button. Re-indexing reads your stored files again and rebuilds the index with the new model. The old index stays in place until the rebuild finishes.

## Deleting a document

Click the delete button next to a document and confirm. The app removes its vectors from the index, its rows from the database and the stored copy of the file. If an upload or re-index is running, the delete waits for it to finish, so the document can't come back.

## Coming back later

Your library is still there when you restart the app. Documents stay indexed until you delete them, so you don't have to upload them again.
