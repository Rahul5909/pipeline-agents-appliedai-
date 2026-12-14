# Manual

Part A is for **operators**: people who run the pipeline and use its output.
Part B is for **developers**: people who change or extend it.

---

# Part A — Operator manual

## A1. Requirements

- Python 3.10 or newer. Check with `python --version`.
- No other packages are needed to run it. `pip install pytest` is needed only to run the tests.
- An API key only if you want to use a real LLM. The mock mode needs none.

## A2. Install

```bash
unzip sop-pipeline.zip && cd sop-pipeline
# optional: install as a command
pip install -e .            # then you can type: sop-pipeline run
```

Every command below works from the project folder without installing.

## A3. Generate the SOP

```bash
python -m sop_pipeline run
```

You will see one line per chapter attempt, for example:

```
[ch04] attempt 0: score=94.0 passed=False issues=1
[ch04] attempt 1: score=100.0 passed=True issues=0
[done] document_score=100.0 all_passed=True -> out/
```

| Option | Default | Meaning |
|---|---|---|
| `--provider` | `mock` | `mock`, `openai` (also any OpenAI-compatible server) or `anthropic` |
| `--model` | provider default | Model name for real providers |
| `--org` | `Example Institute of Technology (synthetic)` | Organisation name printed in the SOP |
| `--chapters` | all | Comma-separated ids, e.g. `ch04,ch05` |
| `--max-revisions` | `2` | Review → revise rounds per chapter |
| `--out` | `out` | Output folder |
| `--temperature` | `0.2` | Sampling temperature for real providers |
| `--quiet` | off | Suppress progress lines |

**Exit codes:**
- `0`: every chapter passed.
- `1`: at least one chapter failed, or there was an error. See `run_report.md`.
- `2`: configuration error, such as a missing API key.

## A4. Read the outputs

1. **`out/sop.md`** is the document.
   - It opens with the emergency banner and an executive summary.
   - The **quick-reference card** (from Chapters 4 and 5) can be printed and displayed.
   - Then come the 10 chapters. Every claim carries `[SOURCE-ID]` tags that resolve in the **References** list, which gives each source's issuer, title, date, provision and URL.
2. **`out/run_report.md`** shows how the document was produced.
   - It gives each chapter's score in each rubric category.
   - It lists every issue the reviewers raised, marked as BLOCKING or note.
   - It shows how many revisions each chapter needed.
3. **`out/sop.json`** holds the same content as structured data, for a website or another system.
4. **`out/llm_calls.jsonl`** has one line per model call: role, chapter, attempt, latency and success. It is an audit trail, and prompts are stored only as hashes.

## A5. Use real LLM providers

| Provider | Environment variables | Example |
|---|---|---|
| OpenAI | `OPENAI_API_KEY`, optional `OPENAI_MODEL` | `--provider openai --model gpt-4o-mini` |
| Ollama (local) | `OPENAI_API_KEY=ollama`, `OPENAI_BASE_URL=http://localhost:11434/v1` | `--provider openai --model llama3.1` |
| Groq, OpenRouter, vLLM, LM Studio | `OPENAI_API_KEY`, `OPENAI_BASE_URL` set to the server's `/v1` URL | `--provider openai --model <name>` |
| Anthropic | `ANTHROPIC_API_KEY`, optional `ANTHROPIC_MODEL` | `--provider anthropic --model claude-sonnet-4-5` |

Never put keys in files that you commit. Use environment variables or a local `.env` file that is not committed.

## A6. Check an edited SOP

If someone edits `sop.json` by hand, re-check it against the same rules:

```bash
python -m sop_pipeline validate out/sop.json
```

## A7. Before real-world use (mandatory)

1. Ask a qualified mental health professional and a legal adviser to review the SOP.
2. Replace the role names with your institution's actual roles, and add on-call numbers and the local hospital's details.
3. Re-check every source in `python -m sop_pipeline sources` against the current official text. Laws and helpline numbers change.
4. Add state-specific rules and any circulars from your regulator.
5. Run a tabletop drill using synthetic scenarios before the SOP takes effect.

## A8. Troubleshooting

| Symptom | Fix |
|---|---|
| `error: OPENAI_API_KEY is not set` | Export the key, or use `--provider mock` |
| `HTTP 401` / `HTTP 404` from a provider | Wrong key or model name. Check `--model` and `OPENAI_BASE_URL` |
| `Cannot reach ...` | The network or a proxy is blocking the call. For local servers, check the server is running |
| A chapter stays `failed` | Open `run_report.md`, read the BLOCKING issues and raise `--max-revisions`. A smaller model may need 3–4 rounds |
| `could not get valid JSON after retries` | The model ignored the JSON instruction. Try a stronger model or a lower `--temperature` |

---

# Part B — Developer manual

## B1. Architecture

```
cli.py ──> pipeline.run_pipeline()
             ├─ PlannerAgent.plan()                     agents/planner.py   (LLM)
             └─ for each chapter
                  ├─ Registry.retrieve()                sources.py          (deterministic)
                  ├─ DrafterAgent.draft()               agents/drafter.py   (LLM)
                  ├─ ComplianceReviewer.review()        agents/reviewers.py (rules)
                  ├─ SafetyReviewer.review()            agents/reviewers.py (rules)
                  ├─ score_chapter()                    rubric.py           (rules)
                  └─ loop: feedback → DrafterAgent (revision) until pass or max revisions
             ├─ EditorAgent.summarise()                 agents/editor.py    (LLM)
             └─ render_markdown() / render_report_markdown()  render.py
```

All LLM agents inherit from `LLMAgent` (`agents/base.py`), which handles four things:

- It calls `provider.complete(system, user, meta)`.
- It extracts JSON from the reply, tolerating code fences and surrounding prose.
- It retries up to 2 times on invalid JSON, adding a repair instruction.
- It logs every call to `CallLog`.

## B2. Data files (`sop_pipeline/data/`)

| File | Purpose |
|---|---|
| `chapters.json` | Chapter plan: id, title, objective, `required_elements`, `required_sources`, `source_tags`, `emergency_chapter` |
| `sources.json` | Source registry: id, title, issuer, type, date, in_force, provision, url, summary, tags |
| `rubric.json` | Rubric weights, pass threshold and the human-readable description of each criterion |
| `chapter_draft.schema.json` | JSON Schema every drafted chapter must satisfy |
| `mock_content.json` | Deterministic replies for the mock provider |

## B3. Common changes

**Add a chapter**
1. Add an entry to `chapters.json`, with an id in the `chNN` pattern.
2. Make sure each of its `required_sources` exists in `sources.json`.
3. Add mock content for it in `mock_content.json`, so mock runs and the tests still pass.
4. Run `python -m sop_pipeline sources --check && python -m pytest -q`.

**Add a source:** add an object to `sources.json` with a unique id and an `https://` URL. Copy the
provision name exactly from the primary document, and update `registry_version` to the date you checked it.

**Add a provider:** subclass `LLMProvider` in `providers/`, implement `complete()` and register it
in `providers/__init__.py:get_provider`. Use only the standard library, or add the dependency to
`pyproject.toml`.

**Change the rubric:** edit the weights in `rubric.json` and the matching logic in `rubric.py`
(`score_chapter`). The criteria must total 100.

**Add a reviewer rule:** add a pattern or check in `agents/reviewers.py`. Decide whether it is
`blocking`, and add a test showing it fires and does not fire.

## B4. Tests

```bash
python -m pytest -q
```

The tests cover:

- **Registry:** integrity, and that required sources are retrieved first.
- **Mock provider:** that it is deterministic and that it shows the revision loop.
- **Schema validation:** good and bad drafts.
- **Reviewer rules:**
  - an unknown citation is blocked;
  - uncited legal claims are flagged;
  - harmful content is blocked;
  - stigmatising language is flagged;
  - negation is handled;
  - emergency chapters must give their helplines.
- **JSON extraction and the parse-retry path:** tested with a provider that fails once then succeeds.
- **End-to-end:** full runs, chapter subsets, failure reporting, deterministic output, and checking that references match citations.
- **The CLI:** `run`, `validate` and `sources --check`.
- **The OpenAI-compatible provider:** run against a local fake HTTP server, with no internet access needed.

## B5. Conventions

- The package has no runtime dependencies.
- Data lives in JSON, and the code stays generic.
- Anything that decides pass or fail is deterministic.
- Prompts are never logged in plain text.
