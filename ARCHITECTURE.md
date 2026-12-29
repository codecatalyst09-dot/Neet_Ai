# Architecture

## The whole system

```mermaid
flowchart LR
  B[Browser] -->|same origin| W[Next.js web app]
  W -->|/api/* rewrite| A[FastAPI]
  A --> P[(PostgreSQL)]
  A --> Q[(Qdrant)]
  A --> R[(Redis, optional)]
  A --> M[Embedding and reranking models, on this server]
  A -.optional.-> L[Any OpenAI-compatible LLM]
  A --> F[(PDF files)]
```

PostgreSQL holds everything that matters. Qdrant holds only copies that can be rebuilt with `reindex`. Redis only counts requests for the rate limits. The browser talks to one origin and never sees an API key.

In development, PostgreSQL and Qdrant run embedded from `.local/`, so nothing has to be installed. The same code uses servers when `DATABASE_URL` and `QDRANT_URL` are set.

| Folder | Contents |
|---|---|
| `apps/api/app/ingestion` | PDF reading, maths layout, syllabus mapping, duplicates, job queue |
| `apps/api/app/rag` | Embeddings, vector store, hybrid search, retrieval evaluation |
| `apps/api/app/agents` | LangGraph workflow, blueprint, validators, model accuracy check |
| `apps/api/app/services` | Exam engine, assistant, uploads |
| `apps/api/app/analytics` | Weakness scores and recommendations |
| `apps/web` | The web app |
| `packages/shared-types` | API types used by the web app |
| `data/syllabus` | The syllabus as data: units, chapters, what was dropped |

## Importing a paper

```mermaid
flowchart LR
  U[Upload, folder or official URL] --> H{Seen before?}
  H -->|same content| X[Skip]
  H --> E[Read text, maths and figures]
  E -->|scanned page| O[OCR] --> V
  E --> V[Validate: 4 options, answer, numbering]
  V --> D[Find repeats across years]
  D --> S[Map to chapter and topic]
  S --> G[Decide eligibility per syllabus version]
  G --> I[Store, then index]
```

- PYQBox papers have their own parser, which rebuilds formulas as LaTeX from glyph positions. A question it cannot convert reliably is shown as printed.
- Any other PDF goes through a general reader, and its questions stay **pending** until an administrator approves them.
- A repeat whose key gives a different answer loses its verified flag.
- Jobs are rows in PostgreSQL, so they survive a restart. Errors in the file itself are not retried. Other errors are, a limited number of times.

**Syllabus versions.** `question_eligibility` stores, for each question and version, whether it may be used and why not. Adding NEET 2027 means copying the 2026 version, editing it, and activating it. Questions are never deleted when the syllabus changes.

## Finding sources

A query runs as a meaning search and a keyword search (BM25) at the same time. Reciprocal rank fusion merges the two lists, and a cross-encoder reorders the top results. Subject, chapter, year and syllabus filters apply inside the search, not after it. The context sent to the model is numbered, and each number maps to a stored citation. The model never writes a source name itself.

## Building a test

```mermaid
flowchart TD
  a[request_analyzer] --> b[syllabus_validator] --> c[blueprint_generator] --> d[pyq_selector]
  d -->|all slots filled| z[assembler]
  d -->|AI questions wanted| e[rag_retriever] --> f[question_generator] --> g[answer_solver] --> h[quality_evaluator] --> i[duplicate_detector] --> j[compliance_checker]
  j -->|failed slots, limited retries| e
  j -->|done| z
```

**The pattern** (`app/agents/pattern.py`) is counted from the bank, using only questions inside the active syllabus:

- *Chapters:* how often NEET asks each one, with recent years counting more.
- *Kinds of question* (statements, matching, numerical and so on) and *difficulty:* each subject's share in the newest three years.

The blueprint gives every slot a chapter, a kind and a difficulty. The selector fills it from past papers. It prefers questions the student has not seen, then the right kind and difficulty, and takes at most 8% of a test from one paper. If a student sets their own difficulty mix, difficulty comes before kind. `GET /api/pattern` and the **Paper pattern** page show the same figures.

**AI question writing is off.** `AI_SCOPE=solutions` is the default: the API refuses AI and mixed tests, question generation, and any chat that is not about one question. The right-hand part of the diagram runs only with `AI_SCOPE=full`, which has no screens in the web app. Each draft would have to pass all of these:

| Gate | Who decides |
|---|---|
| Structure: four different options, one answer, actually asks something | Code |
| Answer: solved twice without seeing the intended answer, with the options in a different order | Model, compared by code |
| Arithmetic: the numbers are recomputed and compared with the options | Code |
| Quality: scored by a second prompt | Model, threshold in code |
| Not a copy of a past or new question | Code |
| Inside the chapter and the syllabus | Code |

A test that cannot be filled with questions that passed fails with a reason. It is never padded. The assembler counts again before saving: a full mock is 180 questions, 45 physics, 45 chemistry and 90 biology.

**Trust.** Agreement between two solves means little if the model is weak, because it can be wrong the same way twice. So a model must first answer 80% of a sample of past questions correctly. Until then its explanations are not saved, and students see a warning.

## Sitting a test

```mermaid
sequenceDiagram
  participant S as Browser
  participant A as API
  S->>A: start
  A-->>S: questions without answers, deadline
  S->>S: answer is kept on the device first
  S->>A: answer (queued and retried while offline)
  S->>A: submit
  A->>A: mark, store result, update chapter scores
  A-->>S: result with key and sources
```

The server's clock decides when time is up; the browser only displays it. An expired test is marked with the answers saved in time. Submitting twice returns the same result. Correct answers, solutions and assistant help on a question are withheld until its test is submitted. If an administrator corrects an answer, every finished test that contained it is marked again.

## Database

```mermaid
erDiagram
  USERS ||--|| USER_PROFILES : has
  USERS ||--o{ MOCK_TESTS : creates
  MOCK_TESTS ||--|{ MOCK_TEST_QUESTIONS : contains
  MOCK_TESTS ||--o{ TEST_ATTEMPTS : "is sat as"
  TEST_ATTEMPTS ||--o{ STUDENT_RESPONSES : records
  TEST_ATTEMPTS ||--o| RESULTS : "is marked as"
  QUESTIONS ||--|{ QUESTION_OPTIONS : has
  QUESTIONS ||--o{ QUESTION_SOURCES : "comes from"
  DOCUMENTS ||--o{ QUESTION_SOURCES : cites
  DOCUMENTS ||--o{ INGESTION_JOBS : "is read by"
  DOCUMENTS ||--o{ KNOWLEDGE_CHUNKS : "is split into"
  SUBJECTS ||--|{ CHAPTERS : has
  CHAPTERS ||--o{ TOPICS : has
  CHAPTERS ||--o{ QUESTIONS : covers
  SYLLABUS_VERSIONS ||--|{ SYLLABUS_UNITS : lists
  SYLLABUS_VERSIONS ||--o{ SYLLABUS_EXCLUSIONS : drops
  SYLLABUS_VERSIONS ||--o{ QUESTION_ELIGIBILITY : decides
  QUESTIONS ||--o{ QUESTION_ELIGIBILITY : has
```

Also: `syllabus_topics`, `question_embeddings` (what is in the index), `performance_analytics`, `ai_generation_logs`, `chat_messages`, `app_settings` and `admin_audit_logs`.

## Security

- httpOnly, SameSite cookie with a signed token. The account is looked up on every request, so blocking one works at once.
- Administrator rights are checked on the server for each endpoint. A test calls all of them as a student and expects a refusal.
- Uploads must really be PDFs, within a size limit, and are stored under generated names. URL imports accept only listed official hosts, obey robots.txt and do not follow redirects.
- Text from documents and students is passed to the model as data. Its output is parsed against a schema, and arithmetic is evaluated by a small parser that accepts nothing but numbers and operators.
- Production start-up refuses development passwords and secrets.

## Decisions worth knowing

| Decision | Reason |
|---|---|
| Jobs run inside the API process | One less service to run. The cost is a single API process |
| Eligibility is stored, not computed per query | Every search and test can filter on it cheaply, and an administrator can see why |
| Small local embedding model | Free, private, and measured as good enough: see [docs/AI_EVALUATION.md](docs/AI_EVALUATION.md) |
| 3D graphics are rendered in Blender ahead of time, not in the browser | Real reflections and shadows on any phone, with no 3D engine to download. The scenes are code, so they can be changed: see [design/README.md](design/README.md) |
| Formulas rebuilt by rules, not by a vision model | The same input always gives the same output, and nothing can be invented |
