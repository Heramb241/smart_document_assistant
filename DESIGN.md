# DESIGN.md: Smart Document Assistant

> Visual and UX source of truth. Built in Streamlit, so we work with Streamlit's components and theme system, not against them.

## 1. Design principles

1. **Answer first.** The chat is the product. Everything else lives in the sidebar.
2. **Show your work.** Every answer carries its sources. Trust comes from being able to check.
3. **Calm, not flashy.** Plain surfaces, one accent color, no gradients, no emoji headers, no stock "AI sparkle" icons.
4. **Always say what's happening.** Processing, searching and failing all have visible text.

## 2. Theme (`.streamlit/config.toml`)

| Token | Light value | Use |
|---|---|---|
| primaryColor | `#2F5D8A` (muted blue) | Buttons, links, active states |
| backgroundColor | `#FFFFFF` | Main area |
| secondaryBackgroundColor | `#F4F5F7` | Sidebar, source cards, inputs |
| textColor | `#1F2328` | Body text |
| font | `sans serif` | Everything |

Extra colors (use via `st.success / st.warning / st.error`, don't hand-roll): success green, warning amber, error red as Streamlit provides.

Dark mode: let Streamlit's built-in dark theme handle it. Don't hardcode colors in custom HTML.

## 3. Typography

- App title: `st.title`, once, short: "Smart Document Assistant"
- Section labels in sidebar: `st.subheader` or `st.caption`
- Body and answers: default markdown size
- Source snippets: `st.caption` or small markdown in a quote block
- No more than 2 heading levels on screen at once

## 4. Spacing and layout

- `st.set_page_config(layout="wide", page_title="Smart Document Assistant")`
- Main column holds chat only. Keep answers readable: max ~800 px content width via a centered container if wide mode feels too stretched.
- Sidebar order (top to bottom):
  1. Upload
  2. Documents (library)
  3. Settings (collapsed `st.expander`)
- Use `st.divider()` between sidebar sections, not extra blank lines.

## 5. Reusable components (build once in `ui/components.py`)

| Component | Built from | Notes |
|---|---|---|
| `upload_panel()` | `st.file_uploader` (multiple) + `st.status` | Shows step-by-step progress per file |
| `doc_list()` | `st.checkbox` per doc + small delete button | Shows name, pages, date in `st.caption` |
| `chat_message()` | `st.chat_message` | User and assistant roles |
| `source_list(sources)` | `st.expander("Sources (3)")` containing one block per source | Format: **file.pdf, p. 12** then snippet. DOCX, TXT and MD show the file name only |
| `confidential_panel(documents)` | `st.caption` + `st.form` with a password field, or a lock button | Only shown when a document is tagged confidential |
| `settings_panel()` | `st.expander("Settings")` with selectbox, sliders | Models, top-k, temperature |
| `empty_state(msg)` | `st.info` | Short, one sentence, tells the next action |

## 6. Interactions

- **Upload:** files process right after they're dropped. `st.status` shows "Reading → Splitting → Embedding → Done". On finish, the doc appears in the library already checked.
- **Ask:** `st.chat_input` at the bottom. On submit: user bubble appears, then a spinner "Searching documents…", then the answer streams in, then the sources expander appears.
- **Delete:** clicking delete asks for confirmation inline ("Delete report.pdf? Yes / Cancel") before removing.
- **Clear chat:** small button at the top of the chat or in the sidebar.
- No animations beyond Streamlit defaults.

## 7. States (copy to use)

| Situation | Component | Copy |
|---|---|---|
| No documents | `st.info` in main area | "Upload a document in the sidebar to start asking questions." |
| Upload box | `st.file_uploader` label | "Drop a PDF, DOCX, TXT or MD file" |
| Docs present, no chat yet | chat placeholder | "Ask anything about your documents" |
| No docs selected | `st.warning` | "Select at least one document to search." |
| Processing | `st.status` | "Processing report.pdf…" with steps |
| Scanned PDF | `st.error` | "No readable text found in scan.pdf. Scanned PDFs aren't supported yet." |
| Wrong file type | `st.error` | "file.xlsx isn't supported. Use PDF, DOCX, TXT or MD." |
| Ollama not running | `st.error` | "Can't reach Ollama at localhost:11434. Start it with `ollama serve`." |
| Ollama too slow | `st.error` | "Ollama took too long to answer. Try again or use a smaller model." |
| Not enough memory | `st.error` | "Ollama doesn't have enough free memory to run the model. Close other apps or use a smaller model." |
| Model not pulled | `st.error` | "Ollama doesn't have the model bge-m3. Pull it with `ollama pull bge-m3`." |
| Model name not set | `st.error` | "Set OLLAMA_CHAT_MODEL in your .env file." |
| Answer not found | normal assistant message | "I couldn't find this in the selected documents." |
| Name not in the documents | normal assistant message, no sources | "I couldn't find "Industrial Warmer" in the selected documents. Did you mean "Industrial Heaters"?" The "Did you mean" part lists up to three names, as "A", "B" or "C", and is left out when nothing is close. |
| Library can't be read | `st.error` + "Reset library" button, nothing else on the page | "Your document library can't be read. Reset it to start with an empty library. Your old files are kept in a backup folder inside the data folder." |
| Stored file missing at re-index | "Failed:" caption in the library | "The original file is missing. Upload it again." |
| Stored file damaged at re-index | "Failed:" caption in the library | "The original file can't be read. Upload it again." |
| Embedding model changed | `st.warning` + button | "Your documents were indexed with a different embedding model. Re-index to keep searching." |
| Upload as confidential | `st.checkbox` under the upload box | "Mark new uploads as confidential". Help: "Only shown after you unlock them with the password." |
| Tag in the library | `st.toggle` under each ready document | "Confidential" |
| No password set up | checkbox and toggles disabled, help text | "Set APP_PASSWORD first to tag documents as confidential." |
| Confidential documents locked | `st.caption` + password field + "Unlock" button in the sidebar | "Confidential documents are locked." If no password is set: "Set APP_PASSWORD to unlock them." |
| Wrong password | `st.error` in the sidebar | "That password is wrong." |
| Too many wrong passwords | `st.error` in the sidebar | "Too many wrong passwords. Try again in 15 minutes." ("1 minute" when one is left) |
| Unlocked | secondary button in the sidebar | "Lock confidential documents", or "Lock and delete confidential documents" when `DELETE_CONFIDENTIAL_ON_END=true` |
| Locked after idle time | `st.info` in the main area | "Confidential documents were locked after 15 minutes without activity." |

## 8. Responsive behavior

- Streamlit collapses the sidebar on narrow screens. Make sure the empty state in the main area tells mobile users to open the sidebar ("Tap › to upload").
- Don't use `st.columns` with more than 2 columns anywhere.

## 9. Accessibility

- Never use color alone to show state. Every status has text.
- All custom HTML (if any) needs real text, not icons only.
- Keep contrast at WCAG AA (the theme above passes).
- Buttons have clear verbs: "Delete", "Re-index all", "Reset library", "Clear chat".

## 10. Page-level layout

```
┌──────────── Sidebar ────────────┐┌──────────────── Main ────────────────┐
│ Upload documents                ││ Smart Document Assistant              │
│ [ drop files here ]             ││                                       │
│ ─────────────                   ││  👤 What is the refund window?        │
│ Documents                       ││  🤖 The refund window is 30 days…     │
│ ☑ policy.pdf    18 pages  [🗑]  ││     ▸ Sources (2)                     │
│ ☑ terms.docx    6 pages   [🗑]  ││                                       │
│ ─────────────                   ││                                       │
│ ▸ Settings                      ││ [ Ask anything about your documents ] │
└─────────────────────────────────┘└───────────────────────────────────────┘
```
