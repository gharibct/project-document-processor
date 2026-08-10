Develop a simple Python program to extract project information from multiple PDF documents and store the consolidated result as a JSON file.

Do not build an API, database integration, queue, Kafka, Celery, frontend, Docker setup, or microservice architecture. Keep the implementation simple and easy to understand.

## 1. Program inputs

The program must accept:

1. `project_id`
2. `processing_type`

   * `project_init`
   * `project_reporting`
3. `reporting_period`

   * Required only when `processing_type` is `project_reporting`
   * Example: `2026-07`, `2026-W31`, or `2026-Q2`

Example command:

```bash
python main.py --project-id PRJ-001 --processing-type project_init
```

Example for project reporting:

```bash
python main.py \
  --project-id PRJ-001 \
  --processing-type project_reporting \
  --reporting-period 2026-07
```

## 2. Input document folders

Use the following folder structure:

```text
project_document_extractor/
├── main.py
├── config/
│   ├── project_init_fields.json
│   └── project_reporting_fields.json
├── input/
│   └── PRJ-001/
│       ├── document_1.pdf
│       ├── document_2.pdf
│       └── meeting_transcript.pdf
├── output/
├── services/
│   ├── pdf_reader.py
│   ├── field_extractor.py
│   ├── result_merger.py
│   └── json_writer.py
├── models/
│   └── extraction_models.py
├── requirements.txt
├── .env.example
└── README.md
```

The program must read all PDF files from:

```text
input/{project_id}/
```

The documents may be mixed and unclassified. They may include:

* Project charter
* Schedule
* Contract
* Status report
* Meeting minutes
* Meeting transcript
* Commercial document
* Governance document
* Any other project document

Do not classify the document before extraction.

Every document may contain information relevant to any configured project field.

## 3. Processing modes

### Project initialization

When `processing_type` is `project_init`, extract information required to create or initialize a project.

Use the field configuration from:

```text
config/project_init_fields.json
```

Include sample fields such as:

* project_name
* project_code
* project_description
* project_manager
* sponsor
* business_unit
* customer_name
* planned_start_date
* planned_end_date
* project_objectives
* project_scope
* contract_number
* contract_value
* currency
* vendor_name
* major_milestones
* assumptions
* dependencies
* initial_risks

### Project reporting

When `processing_type` is `project_reporting`, extract information relevant to the supplied reporting period.

Use the field configuration from:

```text
config/project_reporting_fields.json
```

Include sample fields such as:

* reporting_period
* overall_status
* schedule_status
* cost_status
* scope_status
* quality_status
* current_completion_percentage
* planned_completion_percentage
* achievements
* planned_activities
* delays
* risks
* issues
* dependencies
* decisions
* actions
* milestone_updates
* resource_summary
* customer_feedback
* management_attention_required

For project reporting, the extraction prompt must clearly instruct the AI to extract information relevant to the requested reporting period.

Information from older periods may be used only as context. It must not be presented as the current reporting-period value unless the document indicates that it is still applicable.

## 4. PDF reading

Use `PyMuPDF`.

For every PDF:

* Read text page by page
* Retain the page number
* Retain the document filename
* Skip empty pages
* Combine the extracted page text into manageable chunks
* Preserve the document and page reference for every chunk

Do not implement OCR now.

When a PDF has no extractable text, record it under `unprocessed_documents` in the final JSON.

## 5. Field configuration

The fields must not be hard-coded inside the extraction logic.

Use JSON configuration files.

Example field definition:

```json
{
  "field_key": "planned_end_date",
  "section": "project_schedule",
  "data_type": "date",
  "description": "Approved or currently applicable planned completion date",
  "multiple": false,
  "allow_inference": false
}
```

Example grid field:

```json
{
  "field_key": "risks",
  "section": "raido_registers",
  "data_type": "array",
  "description": "Current project risks found in the documents",
  "multiple": true,
  "allow_inference": false
}
```

Create sample configuration files for both processing modes.

## 6. AI extraction

Use an OpenAI-compatible Python client.

Read these environment variables:

```text
LLM_API_KEY
LLM_BASE_URL
LLM_MODEL
```

The program must send each document chunk to the model together with the relevant field definitions.

The model must be instructed to:

* Extract only information supported by the document
* Never invent missing values
* Return valid JSON only
* Return only fields that are found
* Preserve the exact source text
* Return the document name and page number
* Return a confidence score between 0 and 1
* Identify whether the value is explicit or inferred
* Normalize dates into `YYYY-MM-DD` where possible
* Normalize percentages into numeric values
* Keep array fields as arrays
* Mark tentative, proposed, approved, revised, cancelled, or rejected values where such language is present

Use a result structure like:

```json
{
  "document_name": "meeting_transcript.pdf",
  "page_number": 4,
  "fields": [
    {
      "field_key": "planned_end_date",
      "value": "2026-12-15",
      "confidence": 0.91,
      "extraction_type": "explicit",
      "value_status": "revised",
      "source_text": "The revised completion date is 15 December 2026."
    }
  ]
}
```

Do not ask the model to return hidden chain-of-thought.

## 7. Merge logic

After all documents are processed, merge the extracted information by `field_key`.

For each field:

* Retain all candidate values
* Retain source document
* Retain page number
* Retain source text
* Retain confidence
* Retain value status
* Identify conflicting values
* Select one proposed value where possible
* Never delete alternate values

Use simple selection rules:

1. Approved value is preferred over proposed or tentative value
2. Revised value is preferred over an older value
3. Explicit value is preferred over inferred value
4. Higher-confidence value is preferred when other conditions are equal
5. When values remain uncertain, mark `manual_review_required` as `true`

Example:

```json
{
  "field_key": "planned_end_date",
  "selected_value": "2026-12-15",
  "confidence": 0.91,
  "conflict": true,
  "manual_review_required": true,
  "selection_reason": "Selected the revised explicit value.",
  "source": {
    "document_name": "meeting_minutes.pdf",
    "page_number": 4,
    "source_text": "The revised completion date is 15 December 2026."
  },
  "alternate_values": [
    {
      "value": "2026-11-30",
      "document_name": "project_charter.pdf",
      "page_number": 2,
      "confidence": 0.95
    }
  ]
}
```

## 8. Final JSON structure

For project initialization, generate a file such as:

```text
output/PRJ-001_project_init.json
```

For project reporting, generate a file such as:

```text
output/PRJ-001_project_reporting_2026-07.json
```

Use this structure:

```json
{
  "project_id": "PRJ-001",
  "processing_type": "project_reporting",
  "reporting_period": "2026-07",
  "generated_at": "2026-08-05T15:30:00Z",
  "documents_processed": [
    "status_report.pdf",
    "meeting_minutes.pdf",
    "meeting_transcript.pdf"
  ],
  "unprocessed_documents": [],
  "summary": {
    "documents_processed_count": 3,
    "fields_found_count": 18,
    "conflict_count": 3,
    "manual_review_count": 5
  },
  "sections": {
    "project_status": {},
    "schedule": {},
    "commercial": {},
    "measurement": {},
    "raido_registers": {}
  },
  "fields": {
    "overall_status": {
      "selected_value": "Amber",
      "confidence": 0.88,
      "conflict": false,
      "manual_review_required": false,
      "source": {
        "document_name": "status_report.pdf",
        "page_number": 1,
        "source_text": "Overall project health remains Amber."
      },
      "alternate_values": []
    }
  }
}
```

The `sections` object must be generated by grouping fields according to the `section` value in the configuration file.

Do not use another AI call to split the fields into sections. Use normal Python code.

## 9. Error handling

Handle these cases clearly:

* Missing project input folder
* No PDF files found
* Invalid processing type
* Missing reporting period for project reporting
* PDF without extractable text
* Invalid model JSON response
* LLM API failure
* Output folder not present
* Invalid configuration file

Continue processing the remaining documents when one document fails.

Print a clear final summary in the terminal.

Example:

```text
Project ID: PRJ-001
Processing Type: project_reporting
Reporting Period: 2026-07
Documents found: 6
Documents processed: 5
Documents failed: 1
Fields extracted: 24
Conflicts found: 4
Manual review required: 6
Output: output/PRJ-001_project_reporting_2026-07.json
```

## 10. Code requirements

Keep the code simple.

Create Virtual Environment and start

Use:

* Python 3.12
* PyMuPDF
* Pydantic
* OpenAI-compatible client
* `argparse`
* standard Python logging
* type hints
* small service files
* clear functions
* dataclasses or Pydantic models

Do not use:

* FastAPI
* Flask
* Django
* Database
* SQLAlchemy
* Queue
* Kafka
* Celery
* Redis
* Docker
* MinIO
* Microservices
* Authentication
* Complex architecture patterns

## 11. Deliverables

Generate complete working files, not only explanations or snippets.

Provide:

* `main.py`
* PDF reader
* chunking logic
* LLM extraction logic
* merge logic
* JSON writer
* Pydantic models
* project-init field configuration
* project-reporting field configuration
* `requirements.txt`
* `.env.example`
* `README.md`

The README must explain:

* folder structure
* environment configuration
* how to add PDF files
* how to run project initialization
* how to run project reporting
* output file structure
* known limitations

First create the complete folder structure. Then generate all files. Finally, review the code for missing imports, syntax errors, inconsistent models, and incorrect file paths.
