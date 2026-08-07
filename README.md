# Project Document Extractor

A simple Python program that extracts project information from multiple
project documents (PDF, Word, Excel, PowerPoint, CSV, plain text, email, and
scanned images) and stores the consolidated result as a JSON file.

It is intentionally simple: no API, database, queue, Docker, or microservice
architecture. It is a single CLI script backed by a handful of small,
readable service modules.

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
│   └── llm_calls.log                # Every LLM request/response, for review (auto-created)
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
│   ├── field_extractor.py           # LLM prompt building + call + parsing
│   ├── result_merger.py             # Merge logic (field_key -> selected value)
│   └── json_writer.py               # Writes the final JSON output file
├── models/
│   └── extraction_models.py         # Pydantic models used across the pipeline
├── requirements.txt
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
  - `source` — document name, page number, and exact source text
  - `alternate_values` — every other candidate value found, never deleted

## How extraction works (brief)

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
  failing chunk is logged and skipped, and processing continues.
