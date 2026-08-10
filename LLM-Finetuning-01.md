You are a senior Python AI engineer.

I already have a working Project Document Processor for a Project Governance application.

The current application:

* reads XLSX, DOCX, PDF and TXT / transcript files;
* extracts document text;
* splits documents into chunks;
* sends chunks to a local vLLM server using its OpenAI-compatible API;
* extracts configured Project Governance fields;
* merges the results into JSON.

The current approach is too slow and produces unnecessary conflicts because chunks are processed independently.

A benchmark produced approximately:

```text
Documents processed: 3
LLM calls: 38
LLM extraction time: 413.96 seconds
Total runtime: 416.96 seconds
Fields extracted: 19
Conflicts: 15
Manual review required: 13
```

The new architecture must use **temporary in-memory RAG** across all documents uploaded for one processing request.

The use cases are:

* `project_init`
* `project_reporting`

A user may upload approximately 10–15 heterogeneous documents in one request.

Examples:

* XLSX
* DOCX
* PDF
* TXT
* meeting transcript
* project charter
* statement of work
* contract
* schedule
* commercial sheets
* weekly status reports
* meeting minutes
* RAID registers
* resource plans
* governance reports

The new design must:

1. parse all uploaded documents;
2. split them into meaningful structure-aware chunks;
3. create embeddings locally;
4. store chunks temporarily in an in-memory vector index;
5. retrieve only the most relevant chunks for the configured fields or sections;
6. retrieve supporting evidence from multiple documents together;
7. send that combined evidence to vLLM in a single extraction call per logical field group;
8. allow the LLM to reconcile duplicate, conflicting, historical and current values;
9. return a structured JSON result with source traceability;
10. discard the temporary vector index after processing.

Do not add a persistent vector database in this phase.

Do not add Qdrant, Redis, Kafka, RabbitMQ, Celery, Docker or PostgreSQL.

The objective is to reduce LLM calls and improve cross-document consistency and extraction accuracy.

# 1. Target Architecture

Implement this architecture:

```text
10–15 Uploaded Documents
        ↓
Structure-aware parsers
        ↓
Logical chunks
        ↓
Chunk metadata
        ↓
Local embedding model
        ↓
Temporary in-memory vector index
        ↓
Hybrid retrieval
        ↓
Relevant evidence across all documents
        ↓
Grouped vLLM extraction
        ↓
Cross-document reconciliation
        ↓
Validation
        ↓
Final AI JSON
```

The vector index should exist only for the current processing request.

After JSON generation:

```text
delete / release vector index
```

# 2. Core Design Principle

Do not process every chunk independently with the LLM.

The new process should answer:

> For the information we need, what evidence across all uploaded documents should the LLM see?

The system must retrieve the relevant chunks first and then give the selected evidence to the LLM together.

This is critical for avoiding mismatch and conflict caused by isolated extraction.

# 3. Existing Field Configuration

The application already has configurable extraction fields similar to:

```json
[
  {
    "field_key": "project_name",
    "section": "project_overview",
    "data_type": "string",
    "description": "Official name of the project",
    "multiple": false,
    "allow_inference": false
  },
  {
    "field_key": "planned_end_date",
    "section": "project_schedule",
    "data_type": "date",
    "description": "Approved or currently applicable planned completion date",
    "multiple": false,
    "allow_inference": false
  },
  {
    "field_key": "initial_risks",
    "section": "raido_registers",
    "data_type": "array",
    "description": "Risks identified at project initiation",
    "multiple": true,
    "allow_inference": false
  }
]
```

Do not hard-code the solution for only these fields.

Use the configuration dynamically.

Support optional configuration attributes:

```json
{
  "field_key": "project_name",
  "description": "Official name or title of the project",
  "aliases": [
    "project name",
    "project title",
    "engagement name",
    "assignment name",
    "project long name"
  ],
  "retrieval_hints": [
    "name of the project",
    "official project title"
  ]
}
```

Aliases and retrieval hints must be optional.

# 4. Do Not Query One Field at a Time by Default

Do not create 100 fields and therefore 100 LLM calls.

Group related fields by section.

For Project Initialization, create logical extraction groups such as:

## Project Overview

* project_name
* project_code
* project_description
* project_manager
* sponsor
* business_unit
* customer_name
* project_objectives
* project_scope

## Schedule

* planned_start_date
* planned_end_date
* major_milestones

## Commercial

* contract_number
* contract_value
* currency
* vendor_name

## Governance

configured governance-related fields

## RAIDO

* assumptions
* dependencies
* initial_risks
* issues
* opportunities

The grouping should primarily use the existing `section` value in field configuration.

Do not hard-code only the sections above if configuration provides other sections.

# 5. Structure-Aware Document Parsing

Do not flatten every document blindly before chunking.

Create a common internal chunk representation.

Example:

```python
@dataclass
class DocumentChunk:
    chunk_id: str
    document_id: str
    document_name: str
    document_type: str
    file_type: str
    text: str

    page_number: int | None = None
    sheet_name: str | None = None
    cell_range: str | None = None
    heading: str | None = None
    paragraph_range: str | None = None
    timestamp_range: str | None = None

    metadata: dict = field(default_factory=dict)
```

Every chunk must preserve enough source metadata to trace extracted values back to the original document.

# 6. XLSX Chunking

Use `openpyxl`.

Do not convert the entire workbook to one long text stream.

Preserve:

* workbook name;
* sheet name;
* sheet visibility;
* merged cells;
* row relationships;
* column relationships;
* cell coordinates;
* logical table / region boundaries.

Identify logical regions of populated cells.

Example:

```text
SHEET: Order Acknowledgement
RANGE: A1:H20

ROW 3
A3 = "Customer"
B3 = "PDO"

ROW 5
A5 = "Project Name"
B5 = "Digital Field Optimization"

ROW 14
A14 = "Contract No."
B14 = "CSMSPO00711"
```

A logical Excel chunk should preserve this structure.

Do not assume:

```text
label = current cell
value = immediate cell to the right
```

Values may be:

* to the right;
* below;
* in merged cells;
* multiple cells away;
* in another table column;
* under a heading.

The LLM should infer relationships from the structured chunk.

If a sheet contains a very large lookup/reference table, split it structurally.

Do not permanently discard it.

All chunks should still enter the vector index unless an existing document parser explicitly classifies content as unusable.

# 7. DOCX Chunking

Use `python-docx`.

Preserve:

* headings;
* paragraphs;
* tables;
* paragraph order;
* table order.

Logical chunks should be section-oriented.

Example:

```text
DOCUMENT: Project Charter.docx
SECTION: Commercial Information

The contract was awarded on ...

TABLE:
Contract No | CSMSPO00711
Currency    | OMR
Value       | 221709
```

Do not split in the middle of tables if avoidable.

# 8. PDF Chunking

Use the existing PDF parser.

Preserve:

* page number;
* paragraphs / text blocks;
* tables where available;
* headings where available.

Chunk by meaningful page sections.

If a page is too large, split while preserving page number and local context.

# 9. TXT and Meeting Transcript Chunking

For normal TXT:

* preserve paragraphs;
* detect headings where possible;
* preserve line ranges.

For meeting transcripts:

preserve:

* speaker;
* timestamp where available;
* chronological sequence.

Chunk by:

* topic block where practical;
* speaker groups;
* time windows;
* token limit.

Do not treat transcripts as label/value documents.

# 10. Chunk Size

Make chunk size configurable.

Example:

```env
CHUNK_TARGET_TOKENS=700
CHUNK_OVERLAP_TOKENS=100
CHUNK_MAX_TOKENS=1200
```

These are starting values, not fixed requirements.

Prefer semantic / structural boundaries over arbitrary character splitting.

# 11. Local Embedding Model

Use a local embedding model.

Use `sentence-transformers`.

Make the model configurable:

```env
EMBEDDING_MODEL=BAAI/bge-m3
```

If the existing environment cannot support BGE-M3 efficiently, keep the implementation model-agnostic so another Sentence Transformers-compatible model can be configured.

Create an embedding abstraction such as:

```python
class EmbeddingService:
    def embed_documents(...)
    def embed_query(...)
```

Do not couple the rest of the application directly to a specific embedding model.

# 12. Temporary Vector Index

Use a lightweight in-memory vector index.

Preferred:

```text
FAISS
```

Alternative only if necessary:

```text
hnswlib
```

Do not use a persistent vector DB.

Implement something like:

```python
class InMemoryVectorStore:
    add_chunks(...)
    search(...)
    clear(...)
```

The vector store must maintain mapping between vector IDs and `DocumentChunk` objects.

Lifecycle:

```text
processing starts
→ create index
→ add chunks
→ perform retrieval/extraction
→ clear index
```

# 13. Hybrid Retrieval

Do not rely only on vector similarity.

Implement:

```text
semantic vector similarity
+
lexical / keyword relevance
+
metadata / document-type weighting
```

This is important because values such as:

```text
CSMSPO00711
OMR
2027-03-31
PRJ-001
```

may not embed strongly.

Implement a lightweight hybrid score.

For example:

```text
final_score =
    semantic_weight * semantic_similarity
  + lexical_weight * lexical_score
  + metadata_weight * metadata_score
```

Make weights configurable.

Example:

```env
RETRIEVAL_SEMANTIC_WEIGHT=0.65
RETRIEVAL_LEXICAL_WEIGHT=0.25
RETRIEVAL_METADATA_WEIGHT=0.10
```

Do not obsess over exact values initially. Make them tunable.

For lexical matching use:

* normalized token matching;
* field aliases;
* field descriptions;
* optional `rapidfuzz`.

No Elasticsearch.

# 14. Retrieval Query Generation

For each field group, generate a retrieval query from:

* section name;
* field names;
* field descriptions;
* aliases;
* retrieval hints.

Do not use only:

```text
project manager
```

Generate richer retrieval intent.

Example:

```text
Find current project management ownership information including
project manager, primary PM, project lead, sponsor, customer,
business unit and project identifiers.
```

For schedule:

```text
Find approved or current project schedule information including
planned start date, completion date, revised completion date,
go-live date and major milestones.
```

For commercial:

```text
Find contract and commercial information including contract number,
purchase order number, contract value, currency, supplier/vendor and
commercial terms.
```

# 15. Multi-Query Retrieval

For important sections and grid extraction, support multiple retrieval queries.

Example for risks:

```text
project risks and uncertainties
potential delivery threats
risk register entries
possible project delays
newly identified risks
```

Retrieve top results for each query.

Take the union.

Deduplicate chunks by `chunk_id`.

This is important because a single semantic query may not retrieve all collection items.

# 16. Retrieval Top-K

Make configurable:

```env
RETRIEVAL_TOP_K=8
RETRIEVAL_MAX_UNION_CHUNKS=20
```

For scalar groups, usually use:

```text
Top K 5–10
```

For grids / collections:

```text
union up to 15–30 relevant chunks
```

Do not blindly pass all chunks to the model.

# 17. Document-Type Metadata

Attempt lightweight document classification.

Possible types:

* project_charter
* contract
* statement_of_work
* schedule
* commercial
* risk_register
* issue_register
* weekly_status
* meeting_minutes
* transcript
* resource_plan
* governance_report
* unknown

Classification may use:

* filename;
* heading text;
* simple keyword heuristics.

Do NOT call the LLM once per document solely for classification unless necessary.

Store:

```json
{
  "document_type": "weekly_status"
}
```

as chunk metadata.

# 18. Metadata Weighting

Use document type as a weak ranking signal.

Examples:

For:

```text
contract_value
```

boost:

```text
contract
statement_of_work
commercial
```

For:

```text
current_project_health
```

boost:

```text
weekly_status
governance_report
meeting_minutes
```

For:

```text
planned_end_date
```

boost:

```text
schedule
project_charter
weekly_status
```

Do not make document type an absolute rule.

Relevant information can appear anywhere.

# 19. Project Initialization Extraction Strategy

For `project_init`:

1. parse all documents;
2. generate chunks;
3. embed all chunks;
4. build the temporary index;
5. build extraction groups from field configuration;
6. retrieve evidence for each group;
7. send retrieved evidence to the LLM;
8. reconcile values within that same LLM call;
9. validate;
10. merge group results.

Expected calls should be closer to:

```text
Project Overview     1
Schedule             1
Commercial           1
Governance           1
RAIDO                 2–3
Other configured     as required
```

Target:

```text
approximately 5–10 LLM calls
```

not one call per document chunk.

# 20. Project Reporting Extraction Strategy

Project reporting requires temporal reasoning.

Request context should support:

```json
{
  "processing_type": "project_reporting",
  "project_id": "PRJ-001",
  "reporting_period": "2026-08"
}
```

Retrieval prompts should include the reporting period.

Example:

```text
Current reporting period: August 2026.

Find the most current evidence about project schedule,
progress, delays, milestone changes and revised completion dates.
```

The LLM should distinguish:

* historical value;
* baseline value;
* previous-period value;
* current value;
* proposed/revised value;
* approved value.

# 21. Cross-Document Reconciliation

This is a major requirement.

If retrieved chunks contain:

```text
Project Charter:
End Date = 31-Mar-2027

Contract:
Contract End Date = 31-Dec-2027

Updated Schedule:
Planned Completion = 30-Jun-2027

Meeting Minutes:
Go-live moved to June 2027
```

the LLM must see these together.

Ask it to determine:

* which values refer to the same field;
* which are different concepts;
* which are historical;
* which are current;
* whether there is a real conflict;
* which value should be presented to the user.

Do not blindly merge based on string equality.

# 22. Scalar Output

For scalar fields return:

```json
{
  "field_key": "planned_end_date",
  "value": "2027-06-30",
  "confidence": 0.91,
  "extraction_type": "explicit",
  "value_status": "revised",
  "sources": [
    {
      "document": "Updated_Schedule.xlsx",
      "sheet": "Milestones",
      "cell_range": "A4:H30",
      "source_text": "Planned Completion | 30-Jun-2027"
    },
    {
      "document": "Steering_Minutes.docx",
      "heading": "Schedule",
      "source_text": "Go-live has been moved to June 2027."
    }
  ],
  "alternative_values": [
    {
      "value": "2027-03-31",
      "source": "Project_Charter.pdf"
    }
  ],
  "requires_review": false
}
```

# 23. Grid / Collection Extraction

Grid fields need different handling.

Examples:

* risks;
* issues;
* dependencies;
* assumptions;
* opportunities;
* milestones;
* actions;
* resources;
* KPIs.

Do not treat them like one scalar field.

For each collection:

1. run multiple retrieval queries;
2. union retrieved chunks;
3. deduplicate chunks;
4. send the evidence collection to the LLM;
5. ask the LLM to extract ALL supported items;
6. deduplicate materially identical items;
7. preserve multiple sources;
8. do not merge materially different items.

Example risk output:

```json
[
  {
    "description": "Cybersecurity approval may delay UAT",
    "probability": "MEDIUM",
    "impact": "HIGH",
    "owner": null,
    "status": "open",
    "confidence": 0.89,
    "sources": [
      {
        "document": "Meeting_Minutes.docx",
        "source_text": "Cybersecurity approval may delay UAT."
      },
      {
        "document": "Weekly_Status.pdf",
        "page": 4,
        "source_text": "Cybersecurity approval remains a schedule risk."
      }
    ]
  }
]
```

# 24. Grid Deduplication

Implement semantic / normalized deduplication after LLM extraction.

Examples that may be duplicates:

```text
Cybersecurity approval delay
Delay in cybersecurity approval
Cyber approval may delay UAT
```

Do not merge automatically when meaning materially differs.

Where uncertain:

```json
{
  "possible_duplicate": true,
  "requires_review": true
}
```

# 25. Prompt Design

Use concise prompts.

System intent:

```text
You are an information extraction and reconciliation engine for
Project Governance documents.

Use only the supplied evidence.

Multiple documents may contain the same information, historical
information or conflicting values.

Determine the currently applicable value based on the evidence.

Do not invent missing values.

Preserve all supporting source references.

Return only structured JSON.
```

Do not send long repetitive instructions if they can be enforced through structured output.

# 26. vLLM Structured Output

Continue using the existing local vLLM OpenAI-compatible API.

Where supported by the installed vLLM version, use JSON schema / structured output.

Keep fallback JSON parsing.

The model server must remain external to this code.

Do not change vLLM deployment unless necessary.

# 27. LLM Calls

Use `AsyncOpenAI`.

Support bounded concurrency.

Example:

```env
LLM_MAX_CONCURRENT_REQUESTS=2
```

Use:

```python
asyncio.Semaphore(...)
```

Process independent extraction groups concurrently where safe.

Start with 2 concurrent requests.

# 28. Context Budget

Before sending retrieved chunks to vLLM:

1. calculate / estimate token count;
2. rank chunks;
3. fit within configured context budget;
4. retain the best evidence;
5. avoid splitting chunks again unless absolutely necessary.

Configuration:

```env
LLM_MAX_EVIDENCE_TOKENS=10000
LLM_MAX_OUTPUT_TOKENS=2000
```

For collection/grid extraction, allow a larger configurable evidence budget.

# 29. Retrieval Debugging

Create diagnostic logs such as:

```text
FIELD GROUP: commercial

Query:
contract number, purchase order, contract value, currency, vendor

Retrieved:

1. Contract.pdf page 2 score=0.91
2. OAK.xlsx sheet=Order score=0.87
3. SOW.docx section=Commercial score=0.82
4. Meeting Minutes.docx score=0.41
```

Do not log full confidential chunk content by default.

# 30. LLM Performance Logging

For every LLM request log:

```text
extraction_group
retrieved_chunks
input_tokens
output_tokens
latency
finish_reason
```

At end of run output:

```text
Documents processed
Chunks created
Embeddings generated
Vector index size

Retrieval groups
LLM calls
LLM input tokens
LLM output tokens
LLM total time

Fields extracted
Fields unresolved
Conflicts
Manual review required

Total runtime
```

# 31. Embedding Performance

Batch embeddings.

Do not embed one chunk at a time.

Example configurable batch size:

```env
EMBEDDING_BATCH_SIZE=32
```

Load the embedding model once per application process.

Do not reload it for every document.

# 32. Cache Query Embeddings During One Run

If the same retrieval query is reused, cache its embedding in memory for the current processing request.

# 33. In-Memory Lifecycle

Create a processing context:

```python
class ExtractionContext:
    chunks
    vector_store
    query_cache
    results
```

At completion, explicitly release:

* chunk vector matrix;
* FAISS index;
* query embedding cache;
* temporary extraction context.

# 34. Hybrid Retriever Interface

Create a reusable service:

```python
class HybridRetriever:
    def retrieve(
        query: str,
        top_k: int,
        document_types: list[str] | None = None,
        metadata_filter: dict | None = None
    ) -> list[RetrievedChunk]:
        ...
```

Each result should contain:

```json
{
  "chunk": {},
  "semantic_score": 0.82,
  "lexical_score": 0.65,
  "metadata_score": 0.10,
  "final_score": 0.76
}
```

# 35. Retrieval Query Builder

Create:

```python
class RetrievalQueryBuilder
```

It should build queries from:

* field configuration;
* extraction section;
* aliases;
* descriptions;
* reporting context.

Do not hard-code retrieval query text throughout the codebase.

# 36. Extraction Group Builder

Create:

```python
class ExtractionGroupBuilder
```

Input:

```text
field configuration
```

Output:

```python
ExtractionGroup(
    name="commercial",
    fields=[...],
    retrieval_queries=[...],
    is_collection=False
)
```

For array/grid fields, support:

```text
is_collection=True
```

# 37. Recommended Project Structure

Adapt to the current repository.

Suggested modules:

```text
services/
    parsing/
        base.py
        excel_parser.py
        docx_parser.py
        pdf_parser.py
        text_parser.py

    chunking/
        models.py
        excel_chunker.py
        document_chunker.py
        transcript_chunker.py

    embeddings/
        embedding_service.py

    vector_store/
        in_memory_faiss.py

    retrieval/
        query_builder.py
        hybrid_retriever.py
        lexical_scorer.py
        metadata_scorer.py

    extraction/
        group_builder.py
        extraction_service.py
        scalar_extractor.py
        collection_extractor.py
        llm_client.py
        prompt_builder.py

    reconciliation/
        result_reconciler.py
        conflict_detector.py
        duplicate_detector.py

    validation/
        result_validator.py

    diagnostics/
        performance_logger.py
```

Do not rewrite existing working components unnecessarily.

# 38. Migration Approach

First inspect the existing repository.

Identify:

* document readers;
* chunking code;
* field configuration;
* OpenAI/vLLM client;
* prompt builder;
* extraction loop;
* merge logic;
* JSON writer;
* timing logger.

Then implement incrementally.

Recommended sequence:

1. Add `DocumentChunk`.
2. Update parsers to preserve structure.
3. Add structure-aware chunking.
4. Add embedding service.
5. Add in-memory FAISS store.
6. Add hybrid retrieval.
7. Add retrieval query builder.
8. Add extraction group builder.
9. Replace per-chunk LLM loop with grouped RAG extraction.
10. Add scalar reconciliation.
11. Add collection/grid extraction.
12. Add project-reporting temporal context.
13. Add concurrency.
14. Add diagnostics.
15. Benchmark against current pipeline.

# 39. Legacy Compatibility

Do not delete the current extraction pipeline initially.

Add:

```env
EXTRACTION_PIPELINE=rag
```

Support:

```text
legacy
rag
compare
```

`compare` should execute both pipelines on the same documents and report differences.

# 40. Comparison Report

For `compare` mode report:

```text
Legacy calls
RAG calls

Legacy runtime
RAG runtime

Legacy fields found
RAG fields found

Fields only legacy found
Fields only RAG found

Different scalar values
Different confidence
Different source references

Legacy conflicts
RAG conflicts

Legacy manual review
RAG manual review
```

Do not automatically declare RAG better just because it is faster.

Accuracy must be reviewed.

# 41. Tests

Create unit tests without requiring a live GPU.

Mock:

* embeddings where appropriate;
* vLLM responses.

Test:

## Chunking

* Excel arbitrary cell positions
* label and value on same row
* label and value vertically arranged
* merged cells
* large lookup sheet
* DOCX heading + table
* PDF page chunks
* transcript speaker blocks

## Vector Retrieval

* relevant chunk ranks highly
* irrelevant lookup data ranks low
* exact contract number lexical match
* date lexical match
* semantic synonym match
* metadata boosts
* duplicate retrieval removed

## Scalar Extraction

* same value in multiple documents
* historical and current value
* contract end date versus project completion date
* null value versus explicit value
* conflicting current values

## Collection Extraction

* same risk mentioned in multiple documents
* two similar but different risks
* issue closure
* milestone list
* dependencies
* transcript-derived actions

## Project Reporting

* previous reporting period versus current period
* revised values
* closed issues
* new risks
* current progress

## Pipeline

* vector index created and cleared
* embedding model loaded once
* grouped extraction uses fewer LLM calls than legacy
* source traceability retained
* unresolved fields handled safely

# 42. Accuracy Rules

The LLM must:

* never invent values;
* never treat missing values such as `-`, blank or `N/A` as valid values unless semantically meaningful;
* distinguish similar fields;
* identify historical values;
* identify revised values;
* preserve conflicting evidence;
* prefer current/approved/revised evidence where supported;
* never hide a real conflict merely to return one value.

# 43. Confidence

Do not blindly trust the LLM confidence score.

Create an application-side confidence / review indicator using signals such as:

* retrieval strength;
* number of supporting sources;
* source agreement;
* explicit versus inferred;
* validation result;
* conflict status.

You may retain the raw model confidence separately.

# 44. Final JSON

Keep the final JSON compatible with the existing Project Governance UI as far as practical.

The final output must support:

* scalar fields;
* collection/grid fields;
* confidence;
* source evidence;
* conflicts;
* manual-review indicators.

Do not change downstream output unnecessarily.

# 45. Expected Performance Improvement

The current benchmark used:

```text
38 LLM calls
413.96 seconds LLM time
416.96 seconds total
```

The RAG architecture should aim to reduce calls substantially.

Target for the same extraction configuration:

```text
approximately 5–12 grouped LLM calls
```

depending on the number of configured sections and grids.

Do not achieve this by losing fields.

# 46. Final Validation

After implementation:

1. Run unit tests.
2. Run existing project-init documents using legacy mode.
3. Capture output and metrics.
4. Run the same documents using RAG mode.
5. Compare every extracted field.
6. Investigate any field lost by RAG.
7. Investigate any incorrect new value.
8. Compare conflicts.
9. Compare source traceability.
10. Compare LLM calls.
11. Compare total input tokens.
12. Compare total runtime.
13. Fix unjustified regressions.
14. Produce final comparison metrics.

Do not stop after creating code.

Run and validate the implementation using existing repository test documents wherever possible.

# 47. Do Not Add

Do not add:

* Qdrant
* Chroma persistent storage
* Pinecone
* Elasticsearch
* Redis
* Kafka
* RabbitMQ
* Celery
* PostgreSQL
* Docker
* LangChain
* LangGraph
* cloud LLM APIs

Use straightforward Python services.

The intended stack is:

```text
Python
Existing document parsers
openpyxl
python-docx
Existing PDF parser
sentence-transformers
FAISS
RapidFuzz if useful
AsyncOpenAI
local vLLM
Pydantic
```

# 48. Most Important Principle

Do not optimize by asking:

> Which chunks can we throw away?

Instead implement:

> For each Project Governance field group, retrieve the best available evidence from all uploaded documents and let the LLM reconcile that evidence together.

The temporary RAG index should act as an evidence retrieval layer across the complete document set.

Implement this as working production-quality Python code integrated into the existing repository.
