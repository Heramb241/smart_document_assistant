# Evaluation and release checks

## Measuring answer quality

```
python -m scripts.run_eval
```

The script uses your local Ollama and the models in `.env`. It indexes `tests/fixtures/eval_handbook.pdf`, a made-up 12-page employee handbook, into a temporary folder, so your own library isn't touched. Then it asks the questions in `tests/eval_questions.json`: 16 that the handbook answers and 13 it doesn't. Three of those 13 use a wrong name, to test the name check.

Each answer is printed with PASS or FAIL:

- An answerable question passes if the answer has the expected fact and cites the right page, like `[eval_handbook.pdf, p. 3]`.
- An unanswerable question passes if the reply is "I couldn't find this in the selected documents."

The target is 90% on both groups. The script exits with 0 when that's met, 1 when it isn't, and 2 when it can't reach Ollama. The report also shows how long indexing took and how long each answer took to start.

Read the failures yourself as well. The check looks for numbers and page tags, so a correct answer in different words can still fail.

## Speed targets

Both were measured on 2026-12-14 on a 16 GB laptop CPU.

| Target | Result |
|---|---|
| Index a 100-page text PDF in under 90 s | 71.5 s with `nomic-embed-text` (300 chunks) |
| First word of an answer in under 30 s on a 100-page document, once the model is loaded | 20 to 26 s with `qwen3:1.7b`; 11 to 18 s on the 12-page handbook |

The first targets were 60 s and 3 s, written when the plan used OpenAI. They were relaxed when the project moved to local Ollama only. For comparison, `qwen2.5:7b` took 47 to 73 s to start an answer, and `bge-m3` took 367 s to index the 100-page PDF.

## Release checklist

| Check | How | Status |
|---|---|---|
| 9 of 10 answered with the right page | `python -m scripts.run_eval` | Passes: 16/16 on 2026-12-15 with `qwen3:1.7b` and `nomic-embed-text` |
| 9 of 10 refusals for questions the document doesn't cover | `python -m scripts.run_eval` | Passes: 13/13 in the same run |
| No crashes on 10 sample files across the four types | `tests/test_release.py` | Passes |
| No document text or prompts in the logs | `tests/test_release.py` | Passes |
| Indexing and first-word timing | Eval report, plus a 100-page PDF by hand | Passes, see above |
| Works with the network off | Turn off Wi-Fi, upload and ask | Not run yet. With every non-local connection blocked inside the app's Python process, uploads and answers worked and nothing tried to connect out |
| A new user gets a first answer within 2 minutes | Fresh clone, follow [Getting started](Getting-started.md) | Not run yet |
| Every screen state from `DESIGN.md` section 7 and `PRD.md` section 11 | Tests plus a pass by hand | Passes: checked in a browser on 2026-12-14 with a stand-in for Ollama. "Took too long" and "model name not set" are covered by tests only |

The set grew from 15 and 10 questions to 16 and 13 on 2026-12-15, when the wrong-name questions were added. The 2026-12-15 run used the larger set, with Ollama 0.40.22. Earlier runs on the smaller set scored 15/15 and 10/10: on 2026-12-14 with `qwen3:1.7b` and `nomic-embed-text`, and on 2026-12-13 with `qwen2.5:7b` and `bge-m3`.
