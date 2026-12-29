# API

Generated from the code by `scripts/api_docs.py`. The full request and response schemas are at `/api/docs` on a running server.

- **Session.** `POST /api/auth/login` sets an httpOnly cookie. Scripts can send the same token as `Authorization: Bearer <token>`.
- **Access.** `/api/admin/*` and `/api/ai/generate-questions` need an administrator (403 otherwise). `/api/public/*`, `/api/health` and sign-in are open. Everything else needs a signed-in account (401 otherwise), and a student only ever sees their own tests.
- **Errors.** `{"detail": "a sentence that can be shown to a person"}`. Validation errors (422) add `errors: [{field, message}]`. Every response carries `X-Request-ID`, which also appears in the server log.
- **Lists.** Paged lists take `page` and `size` and return `{items, total, page, size}`.
- **Limits.** Sign-in, uploads, test creation and AI calls are limited. A refused call gets 429 with `Retry-After`.

## Public

| Method | Path | Body | What it does |
|---|---|---|---|
| `GET` | `/api/public/stats` |  | Size of the question bank for the landing page. Counts only; no questions, no accounts. |

## Sign-in

| Method | Path | Body | What it does |
|---|---|---|---|
| `POST` | `/api/auth/login` | JSON `LoginIn` | Signs in one of the two configured accounts and sets an httpOnly session cookie. |
| `POST` | `/api/auth/logout` |  | Logout |
| `GET` | `/api/auth/me` |  | Me |
| `PATCH` | `/api/auth/me` | JSON `ProfileIn` | Update Me |

## Syllabus and papers

| Method | Path | Body | What it does |
|---|---|---|---|
| `GET` | `/api/syllabus` |  | The selected syllabus: official units with the chapters mapped to each, and what the version leaves out. |
| `GET` | `/api/pattern` |  | What recent papers look like: questions per chapter, kinds of question and difficulty. Full mocks follow it. |
| `GET` | `/api/subjects` |  | Subjects |
| `GET` | `/api/chapters` |  | Chapters of the syllabus with the number of verified questions available for each. |
| `GET` | `/api/topics` |  | Topics |
| `GET` | `/api/papers` |  | Previous-year papers in the bank, and how many of their questions the active syllabus still covers. |

## Tests and attempts

| Method | Path | Body | What it does |
|---|---|---|---|
| `POST` | `/api/mock-tests/generate` | JSON `GenerateTestIn` | Create a test. Previous-year tests are ready at once; tests with AI questions report progress until status is `ready`. |
| `GET` | `/api/mock-tests` |  | List Tests |
| `GET` | `/api/mock-tests/{test_id}` |  | Get Test |
| `DELETE` | `/api/mock-tests/{test_id}` |  | Hides the test. Finished results stay in the student's analytics. |
| `POST` | `/api/mock-tests/{test_id}/start` |  | Start, or resume if an attempt is already open. |
| `POST` | `/api/mock-tests/{test_id}/submit` |  | Submit the open attempt. Submitting again returns the stored result. |
| `GET` | `/api/attempts/{attempt_id}` |  | Everything the exam screen needs. Answers and solutions are never part of this payload. |
| `POST` | `/api/attempts/{attempt_id}/answer` | JSON `AnswerIn` | Answer |
| `GET` | `/api/attempts/{attempt_id}/result` |  | Result |
| `GET` | `/api/attempts/{attempt_id}/analysis` |  | The result plus every question with the student's answer, the key, its source, and what to practise next. |
| `GET` | `/api/analytics/dashboard` |  | Dashboard |
| `GET` | `/api/media/questions/{question_id}/figures/{index}` |  | Figure |
| `GET` | `/api/media/questions/{question_id}/original` |  | The question exactly as printed in the source paper. |

## Assistant and AI

| Method | Path | Body | What it does |
|---|---|---|---|
| `GET` | `/api/ai/status` |  | What the language model may be used for, so the interface offers only what works. |
| `POST` | `/api/ai/chat` | JSON `ChatIn` | Chat |
| `GET` | `/api/ai/threads` |  | Threads |
| `GET` | `/api/ai/threads/{thread_id}` |  | Thread |
| `DELETE` | `/api/ai/threads/{thread_id}` |  | Delete Thread |
| `POST` | `/api/ai/explain-question` | JSON `ExplainIn` | Explain |
| `POST` | `/api/ai/generate-questions` | JSON `GenerateQuestionsIn` | Write new questions for one chapter. They go to the review queue and reach students only after approval. |

## Administration

| Method | Path | Body | What it does |
|---|---|---|---|
| `GET` | `/api/admin/overview` |  | Overview |
| `GET` | `/api/admin/analytics` |  | Activity and question quality signals, from stored attempts only. |
| `POST` | `/api/admin/documents/upload` | form `Body_upload_api_admin_documents_upload_post` | Store one PDF and queue it for ingestion. |
| `POST` | `/api/admin/documents/bulk-upload` | form `Body_bulk_upload_api_admin_documents_bulk_upload_post` | Store several PDFs. One bad file does not stop the others; each gets its own outcome. |
| `POST` | `/api/admin/documents/from-url` | JSON `UrlIngestIn` | Fetch a public PDF from an allow-listed official site. |
| `GET` | `/api/admin/documents` |  | Documents |
| `GET` | `/api/admin/ingestion/jobs` |  | Jobs |
| `POST` | `/api/admin/ingestion/jobs/{job_id}/retry` |  | Retry |
| `GET` | `/api/admin/questions` |  | Questions |
| `GET` | `/api/admin/questions/{question_id}` |  | Question |
| `PATCH` | `/api/admin/questions/{question_id}` | JSON `QuestionPatch` | Correct, approve or reject a question. Finished tests are marked again when the answer changes. |
| `DELETE` | `/api/admin/questions/{question_id}` |  | Takes a question out of the bank. Past tests that used it keep it. |
| `GET` | `/api/admin/syllabus/{version_id}/rules` |  | Rules |
| `PATCH` | `/api/admin/syllabus/entries/{entry_id}` | JSON `SyllabusTopicPatch` | Include or leave out one chapter or topic, then recompute which questions are eligible. |
| `PATCH` | `/api/admin/syllabus/exclusions/{exclusion_id}` | JSON `ExclusionPatch` | Edit Exclusion |
| `POST` | `/api/admin/syllabus/{version_id}/clone` | JSON `SyllabusCloneIn` | Start next year's syllabus as an inactive copy, then edit what changed. |
| `PATCH` | `/api/admin/syllabus/{version_id}` | JSON `SyllabusVersionPatch` | Edit Version |
| `GET` | `/api/admin/users` |  | Users |
| `PATCH` | `/api/admin/users/{user_id}` | JSON `UserPatch` | Edit User |
| `GET` | `/api/admin/settings/model` |  | The API key itself is never returned; it can only be set through the environment. |
| `PUT` | `/api/admin/settings/model` | JSON `ModelConfigIn` | Set Model |
| `POST` | `/api/admin/settings/model/test` |  | One tiny real request, so a wrong key or model name shows up here and not in a student's test. |
| `POST` | `/api/admin/settings/model/check` |  | Measure the model on past questions with known answers. Until it passes, its questions reach students only after review. |
| `GET` | `/api/admin/ai-logs` |  | Ai Logs |
| `GET` | `/api/admin/audit-log` |  | Audit Log |

## Health

| Method | Path | Body | What it does |
|---|---|---|---|
| `GET` | `/api/health` |  | Health |
