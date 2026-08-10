# Project Document Extractor

A simple Python program that extracts project information from multiple
project documents (PDF, Word, Excel, PowerPoint, CSV, plain text, email, and
scanned images) and stores the consolidated result as a JSON file.

It is intentionally simple: no persistent database, queue, Docker, or
microservice architecture. It is a single CLI script backed by a handful of
small, readable service modules.

Two extraction pipelines are available, selected via `EXTRACTION_PIPELINE`:

- **`legacy`** (default) — one LLM call per document chunk (page/sheet/slide).
  Simple, but slow and prone to unnecessary cross-document conflicts on
  larger document sets since every chunk is extracted in isolation.
- **`rag`** — parses all documents, chunks them structure-aware, embeds them
  locally, retrieves the best evidence per configured field group across
  *all* documents, and sends one grouped extraction call per group
  (typically 5-12 calls instead of one per chunk), letting the LLM
  reconcile conflicting/historical/current values using cross-document
  evidence in a single call. See [RAG extraction pipeline](#rag-extraction-pipeline) below.
- **`compare`** — runs both and prints a comparison report.

## Folder structure

```text
project_document_extractor/
├── main.py                          # CLI entry point / orchestration
├── config/
│   ├── project_init_fields.json     # Fields extracted for project_init
│   └── project_reporting_fields.json# Fields extracted for project_reporting
├── input/
│   └── PRJ-001/                     # Put a project's documents here (by project_id)
├── output/                          # Generated JSON results are written here
├── logs/
│   ├── llm_calls.log                 # Legacy pipeline: every LLM request/response (auto-created)
│   └── rag_calls.log                 # RAG pipeline: requests/responses + retrieval/perf diagnostics
├── services/
│   ├── document_reader.py           # Finds input files + dispatches by file extension
│   ├── document_types.py            # Shared chunk/result data structures + chunking
│   ├── pdf_reader.py                # PyMuPDF text extraction + chunking
│   ├── docx_reader.py                # Word (.docx) reader
│   ├── excel_reader.py              # Excel (.xlsx / .xls) reader
│   ├── pptx_reader.py                # PowerPoint (.pptx) reader
│   ├── csv_reader.py                # CSV reader
│   ├── text_reader.py               # Plain text (.txt) reader
│   ├── email_reader.py              # Email (.eml / .msg) reader
│   ├── image_reader.py              # Standalone scanned image reader (OCR)
│   ├── ocr_reader.py                # OCR engine (Tesseract) shared by pdf/image readers
│   ├── field_extractor.py           # Legacy: LLM prompt building + call + parsing (per chunk)
│   ├── result_merger.py             # Legacy: merge logic (field_key -> selected value)
│   ├── json_writer.py               # Writes the final JSON output file
│   └── rag/                         # RAG pipeline (see "RAG extraction pipeline" below)
│       ├── pipeline.py               # Orchestrates the whole RAG run
│       ├── context.py                # ExtractionContext (temporary per-run state)
│       ├── chunking/                 # DocumentChunk model, token estimator, token-budget splitter
│       ├── parsing/                  # Structure-aware xlsx/docx/pdf/txt parsers + legacy-reader fallback
│       ├── embeddings/               # Local embedding model wrapper (sentence-transformers)
│       ├── vector_store/             # In-memory FAISS vector store
│       ├── retrieval/                # Hybrid (semantic+lexical+metadata) retriever + query builder
│       ├── extraction/               # Extraction groups, prompt building, scalar/collection extractors, LLM client
│       ├── reconciliation/           # Post-LLM result reconciliation + duplicate detection
│       ├── validation/               # Placeholder rejection + application-side confidence
│       └── diagnostics/              # Retrieval debug logging + end-of-run summary
├── models/
│   └── extraction_models.py         # Pydantic models used across both pipelines
├── tests/                           # Mocked test suite (no live model/LLM needed) - see "Running tests"
├── requirements.txt
├── requirements-dev.txt             # requirements.txt + pytest/pytest-asyncio
├── pytest.ini
├── .env.example
└── README.md
```

## Environment configuration

1. Create and activate a virtual environment (Python 3.12):

   ```bash
   python -m venv .venv
   # Windows
   .venv\Scripts\activate
   # macOS / Linux
   source .venv/bin/activate
   ```

2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

   This includes the RAG pipeline's dependencies (`sentence-transformers`,
   `faiss-cpu`, `rapidfuzz`, `numpy`). `sentence-transformers` pulls in
   PyTorch, which is a large download (roughly 1-2GB) - if you only ever
   plan to use `EXTRACTION_PIPELINE=legacy`, these are never imported at
   runtime (see [RAG extraction pipeline](#rag-extraction-pipeline)), but
   they are still installed by this command as written. For running the
   test suite, use `pip install -r requirements-dev.txt` instead (adds
   `pytest`/`pytest-asyncio`).

3. Copy `.env.example` to `.env` and fill in your OpenAI-compatible LLM
   credentials:

   ```text
   LLM_API_KEY=your-api-key-here
   LLM_BASE_URL=https://api.openai.com/v1
   LLM_MODEL=gpt-4o-mini
   ```

   `LLM_BASE_URL` can point at any OpenAI-compatible endpoint (OpenAI itself,
   Azure OpenAI-compatible gateways, local LLM servers, etc.), as long as it
   implements the `chat.completions` API.

## How to add input documents

Create a folder named after the project id under `input/`, and place the
project's documents directly inside it:

```text
input/PRJ-001/document_1.pdf
input/PRJ-001/budget_tracker.xlsx
input/PRJ-001/meeting_transcript.pdf
input/PRJ-001/status_deck.pptx
```

Documents can be of any project type (charter, schedule, contract, status
report, meeting minutes/transcript, commercial or governance documents,
etc.) and are **not** classified before extraction — every document is
scanned against every configured field.

Supported file types:

| Extension(s)              | Read via                          | Notes |
|----------------------------|------------------------------------|-------|
| `.pdf`                     | PyMuPDF (+ OCR fallback)          | Page-by-page |
| `.docx`                    | python-docx                       | Paragraphs + tables, whole file as one location |
| `.xlsx`, `.xls`            | openpyxl / xlrd                   | One location per sheet |
| `.pptx`                    | python-pptx                       | One location per slide, includes tables + speaker notes |
| `.csv`                     | Python's built-in `csv` module    | Whole file as one location |
| `.txt`                     | Plain read                        | Whole file as one location |
| `.eml`                     | Python's built-in `email` module  | Headers + body |
| `.msg`                     | extract-msg                       | Outlook message headers + body |
| `.png`, `.jpg`/`.jpeg`, `.tif`/`.tiff`, `.bmp` | OCR (Tesseract) | Standalone scanned images |

Not supported: legacy binary `.doc` and `.ppt` (convert to `.docx`/`.pptx`
first) and Microsoft Project `.mpp` files. Files with these extensions are
recorded under `unprocessed_documents` with a clear reason instead of being
silently skipped or crashing the run.

Files whose name starts with `.` (hidden files, e.g. `.DS_Store`) or `~`
(temp/lock files created by Word/Excel/PowerPoint while a file is open, e.g.
`~$report.docx`) are ignored during the input scan — they never reach
`documents_processed` or `unprocessed_documents`.

For every non-PDF format, `page_number` in the output represents the most
meaningful location for that format: sheet number for Excel, slide number
for PowerPoint, and `1` for single-location formats (Word, CSV, text,
email, standalone images).

## How to run project initialization

```bash
python main.py --project-id PRJ-001 --processing-type project_init
```

This uses the field definitions in `config/project_init_fields.json` and
writes `output/PRJ-001_project_init.json`.

## How to run project reporting

```bash
python main.py \
  --project-id PRJ-001 \
  --processing-type project_reporting \
  --reporting-period 2026-07
```

`--reporting-period` is required for this mode. It accepts monthly
(`2026-07`), weekly (`2026-W31`), or quarterly (`2026-Q2`) formats — the value
is passed through to the LLM prompt as-is, instructing it to extract
information relevant to that specific period only (older information is used
only as background context).

This uses the field definitions in `config/project_reporting_fields.json` and
writes `output/PRJ-001_project_reporting_2026-07.json`.

## Output file structure

The output JSON contains:

- `project_id`, `processing_type`, `reporting_period`, `generated_at`
- `documents_processed` — filenames successfully read and sent for extraction
- `unprocessed_documents` — documents that had no extractable text or failed
  extraction entirely, each with a `reason`
- `summary` — counts of documents processed, fields found, conflicts, and
  fields flagged for manual review
- `sections` — merged fields grouped by the `section` value from the field
  configuration file (grouping is done in plain Python, not by another AI
  call)
- `fields` — every merged field, keyed by `field_key`, each containing:
  - `selected_value`, `confidence`, `conflict`, `manual_review_required`
  - `selection_reason` — why this value was chosen
  - `source` — document name, page number, exact source text, and (RAG
    pipeline only) a richer `location` string (e.g. `"sheet 'Order' (A5:C5)"`
    or `"section 'Schedule'"`) when a single page number can't capture it
  - `alternate_values` — every other candidate value found, never deleted
  - `application_confidence` — (RAG pipeline only) a confidence indicator
    derived from retrieval strength/source agreement/conflict status,
    kept separate from the model's own raw `confidence` (`null` for the
    legacy pipeline)

For collection/grid fields (`multiple: true`), `selected_value` is a list of
items rather than a single value; under the RAG pipeline each item also
carries its own `sources`, `possible_duplicate`, and `requires_review` flags
(see [Grid/collection extraction](#rag-extraction-pipeline) below).

## How extraction works: legacy pipeline (brief)

1. Every supported file under `input/{project_id}/` is read by the reader
   for its file type (`services/document_reader.py` dispatches by
   extension). PDF pages with no native text layer fall back to OCR (see
   below) when Tesseract is available. Text is split into chunks of
   ~4000 characters; the document name and location (page/sheet/slide/1)
   are preserved on every chunk.
2. Each chunk is sent to the LLM together with the relevant field
   definitions from the config file. The model is instructed to return only
   fields it actually finds, with confidence, explicit/inferred type, value
   status (tentative/proposed/approved/revised/cancelled/rejected), and the
   exact source text — as JSON only.
3. All chunk results are merged by `field_key` using simple, deterministic
   Python rules (no extra AI call):
   1. Approved beats proposed/tentative
   2. Revised beats an older value
   3. Explicit beats inferred
   4. Higher confidence wins when otherwise equal
   5. Remaining ties/uncertainty are flagged with `manual_review_required`
4. The result is grouped into `sections` and written to
   `output/{project_id}_{processing_type}[_{reporting_period}].json`.

This is one LLM call **per chunk**, so a large document set means a large
number of calls, each with no visibility into what other documents say.

## RAG extraction pipeline

Set `EXTRACTION_PIPELINE=rag` (or `compare`) in `.env` to use the
alternative architecture instead of (or alongside) the legacy per-chunk
pipeline:

```text
Uploaded documents
      -> structure-aware parsers (xlsx/docx/pdf/txt; other formats fall
         back to the existing legacy readers, see below)
      -> token-budget chunks (services/rag/chunking/)
      -> local embeddings (sentence-transformers, CPU)
      -> temporary in-memory FAISS index (services/rag/vector_store/)
      -> hybrid retrieval per configured field group
         (semantic + lexical + document-type signals, services/rag/retrieval/)
      -> one grouped LLM call per field group, reconciling
         historical/current/conflicting evidence in that single call
         (services/rag/extraction/)
      -> post-LLM reconciliation + duplicate detection + validation
         (services/rag/reconciliation/, services/rag/validation/)
      -> same FinalOutput JSON shape as the legacy pipeline
      -> temporary index and caches explicitly released
```

Fields are grouped by their `section` value from the config file (never
hard-coded), split into a scalar group and a collection group when a
section mixes both, so a handful of grouped LLM calls replace one call per
document chunk. `.doc`, `.ppt`, and `.mpp` are still unsupported (see
[Known limitations](#known-limitations)); every other currently-supported
format (`.pptx`, `.csv`, `.eml`/`.msg`, `.xls`, standalone images) is parsed
via the existing legacy readers and still flows through the RAG pipeline —
only `.xlsx`/`.docx`/`.pdf`/`.txt` get the richer structure-aware parsers
(cell coordinates and merged cells for Excel, true paragraph/table order
and headings for Word, text blocks for PDF, speaker/timestamp grouping for
meeting transcripts).

### Grid/collection extraction

Array fields (`multiple: true`, e.g. `risks`, `dependencies`) are retrieved
with multiple query variants and extracted together as a list. The same
underlying risk mentioned in two documents is merged into one item with
multiple sources; items that are similar but not confidently identical are
kept separate and flagged `requires_review` rather than silently merged or
silently treated as unrelated.

### Configuration

All of the following are read from `.env` (see `.env.example` for the full
list with defaults): `EXTRACTION_PIPELINE`, chunk sizing
(`CHUNK_TARGET_TOKENS`/`CHUNK_OVERLAP_TOKENS`/`CHUNK_MAX_TOKENS`, kept under
512 tokens so text is never silently truncated by the default embedding
model), the embedding model (`EMBEDDING_MODEL`, defaults to
`BAAI/bge-small-en-v1.5` — small and CPU-friendly; swap in any other
Sentence-Transformers-compatible model), hybrid retrieval weights and
top-k/union-size caps (`RETRIEVAL_*`), and grouped-call concurrency/budget
(`LLM_MAX_CONCURRENT_REQUESTS`, `LLM_MAX_EVIDENCE_TOKENS`,
`LLM_MAX_OUTPUT_TOKENS`).

### `compare` mode

`EXTRACTION_PIPELINE=compare` runs both pipelines against the same input,
writes both output files (`..._legacy.json` and `..._rag.json`), and prints
a comparison report: call counts, runtimes, fields found by only one side,
differing values, conflicts, and manual-review counts. It does not declare
a winner — accuracy differences need a human look, not just a speed
comparison.

### Performance notes (measured, not estimated)

- The embedding model is loaded lazily and only when `rag`/`compare` mode
  actually runs — `EXTRACTION_PIPELINE=legacy` never imports
  `sentence-transformers`/`torch` and pays none of this cost.
- On this project's development machine, importing `sentence-transformers`
  plus loading the (locally cached) model took **~30-45 seconds**, separate
  from actual embedding compute (which was fast: well under a second for a
  few hundred short chunks once the model was loaded). This import/load
  cost is paid once per CLI invocation (a fresh Python process each run),
  not once per document. Your hardware may differ; if this becomes a
  bottleneck for many small/quick runs, consider batching multiple
  projects per invocation or keeping a long-running process instead of
  invoking the CLI fresh each time (not implemented here, to keep this a
  simple script per the original requirements).
- The whole point of the RAG pipeline is fewer, grouped LLM calls (typically
  5-12) instead of one call per document chunk — even with the fixed
  embedding-model tax above, this should still be substantially faster than
  the legacy pipeline once you're processing more than a handful of chunks,
  but always verify with `compare` mode against your own documents and LLM
  endpoint rather than assuming.

### Diagnostics

`logs/rag_calls.log` (separate from the legacy pipeline's
`logs/llm_calls.log`) contains, per grouped extraction call: the full
prompt and response, and a `PERF` line with retrieved-chunk count,
input/output tokens, latency, and finish reason. It also contains, per
retrieval, a ranked list of `document | location | score` — filenames and
scores only, **not** full chunk text, so confidential document content
isn't written to disk by default. An end-of-run summary (documents/chunks/
embeddings/index size, retrieval groups, LLM calls and tokens, fields
extracted/unresolved, conflicts, manual review, total runtime) prints to
the console — a fixed ~9 lines regardless of how large the run is.

### Running tests

```bash
pip install -r requirements-dev.txt
pytest
```

The suite (`tests/`) covers chunking edge cases, the four structure-aware
parsers, hybrid retrieval ranking (including the exact-match-vs-semantic
scenario that motivates using lexical scoring at all), scalar/collection
extraction, duplicate detection, validation, and pipeline lifecycle
(index released after each run, embedding model loaded once, grouped calls
instead of one-per-chunk, source traceability, unresolved fields handled
safely) — all against fake/deterministic embeddings and a fake LLM client,
so it runs in seconds with no GPU, model download, or live LLM endpoint.

## LLM request/response logging

Every LLM call's full prompt and raw response is written to
`logs/llm_calls.log` (created automatically on first run), so you can see
exactly what was sent and what came back for any chunk. This is separate
from the console log — console output stays short (progress + the
`[TIMER]`/summary lines); the full prompt/response text only goes to the
log file. Each entry is tagged with the source document, page/sheet/slide
number, and chunk index so you can trace a specific field's value back to
the exact call that produced it. The file is appended to across runs, so
delete it if you want a clean slate.

## OCR / scanned documents

PDF pages with no native text layer (typically scanned pages) automatically
fall back to OCR using [Tesseract](https://github.com/tesseract-ocr/tesseract)
via `pytesseract`. This is a per-page fallback, so a PDF that mixes native
text pages with scanned pages (e.g. a scanned signature page appended to an
otherwise native-text contract) is handled correctly. Standalone scanned
images (`.png`, `.jpg`, `.tif`, `.bmp`) are also OCR'd directly.

Tesseract itself is a system binary and is **not** installed by
`pip install -r requirements.txt`. Install it separately:

- **Windows**: install via the
  [UB-Mannheim Tesseract installer](https://github.com/UB-Mannheim/tesseract/wiki),
  then either add it to `PATH` or set `TESSERACT_CMD` in `.env` to the full
  path of `tesseract.exe` (e.g. `C:\Program Files\Tesseract-OCR\tesseract.exe`).
- **macOS**: `brew install tesseract`
- **Linux (Debian/Ubuntu)**: `sudo apt install tesseract-ocr`

If Tesseract is not installed, PDF pages with no text layer are skipped and
standalone image files are recorded under `unprocessed_documents` with
reason "OCR unavailable (Tesseract not installed)". OCR text is flagged to
the LLM as potentially noisy, so extraction confidence for OCR'd content
tends to be lower than for native-text content.

## Known limitations

- OCR quality depends on scan resolution/clarity; handwriting is not
  supported. OCR'd content is also slower to process than native-text
  content.
- Legacy binary `.doc` and `.ppt` files are not supported (no lightweight
  pure-Python reader exists for them); convert to `.docx`/`.pptx` first.
  Microsoft Project `.mpp` files are also not supported.
- Word/CSV/text/email files are treated as a single location
  (`page_number` is always `1`); there is no sub-document page reference
  for these formats the way there is for PDF, Excel, or PowerPoint.
- The "revised beats an older value" rule is approximated using the
  `value_status` the model assigns per candidate (not real document
  timestamps), since documents don't reliably expose authoritative dates.
- Chunking is done per-page (with large pages split further); it does not
  attempt semantic/section-aware splitting.
- The merge logic is intentionally simple heuristics, not a certainty
  guarantee — always check `manual_review_required` and `alternate_values`
  before treating `selected_value` as final.
- Requires a working OpenAI-compatible LLM endpoint; extraction quality
  depends entirely on the underlying model.
- No retries/backoff are implemented for transient LLM API failures; a
  failing chunk (legacy) or group (RAG) is logged and skipped, and
  processing continues.
- RAG pipeline: the ~30-45s embedding model import/load cost (see
  [Performance notes](#rag-extraction-pipeline)) is paid on every CLI
  invocation where `rag`/`compare` mode runs, even for a single small
  document.
- RAG pipeline: retrieval quality depends on the `aliases`/`retrieval_hints`
  populated in the field config and on the local embedding model chosen;
  a poorly-described field or an unusual document layout can still miss
  evidence that the legacy pipeline's brute-force per-chunk scan would
  have found. `compare` mode is the way to catch this on your own data.
- RAG pipeline: only `.xlsx`/`.docx`/`.pdf`/`.txt` get dedicated
  structure-aware parsing; other supported formats (`.pptx`, `.csv`,
  `.eml`/`.msg`, `.xls`, images) fall back to the same flattened-text
  reading the legacy pipeline uses for those formats.
- RAG pipeline: the in-memory FAISS index and embeddings exist only for the
  duration of one CLI run and are not persisted or cached between runs;
  re-running against the same documents re-embeds and re-indexes everything
  from scratch.
