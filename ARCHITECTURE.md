# Architecture

## The whole system

```mermaid
flowchart LR
  B[Browser] -->|same origin| W[Next.js web app]
  W -->|/api/* rewrite| A[FastAPI]
  A --> P[(PostgreSQL with pgvector)]
  A --> R[(Redis, optional)]
  A --> M[Embedding and reranking models, on this server]
  A -.optional.-> L[Any OpenAI-compatible LLM]
  A --> F[(PDF files)]
```

PostgreSQL holds everything, including the search index, which `reindex` can build again. Redis only counts requests for the rate limits. The browser talks to one origin and never sees an API key.

In development, PostgreSQL runs embedded from `.local/`, so nothing has to be installed. The same code uses a server when `DATABASE_URL` is set.

| Folder | Contents |
|---|---|
| `apps/api/app/ingestion` | PDF reading, maths layout, syllabus mapping, duplicates, job queue |
| `apps/api/app/rag` | Embeddings, vector store, hybrid search, retrieval evaluation |
| `apps/api/app/agents` | LangGraph workflow, blueprint, validators, model accuracy check |
| `apps/api/app/services` | Exam engine, assistant, uploads |
| `apps/api/app/analytics` | Weakness scores and recommendations |
| `apps/web` | The web app |
| `packages/shared-types` | API types used by the web app |
| `data/syllabus` | The syllabus as data: chapters and topics, what was dropped, the sections of the NCERT books, and the words that point to a topic |

## Importing a paper

```mermaid
flowchart LR
  U[Upload, folder or official URL] --> H{Seen before?}
  H -->|same content| X[Skip]
  H --> E[Read text, maths and figures]
  E -->|scanned page| O[OCR] --> V
  E --> V[Validate: 4 options, answer, numbering]
  V --> D[Find repeats across years]
  D --> S[Topic, and where the books teach it]
  S --> G[Decide eligibility per syllabus version]
  G --> I[Store, then index]
```

- PYQBox papers have their own parser, which rebuilds formulas as LaTeX from glyph positions. A question it cannot convert reliably gets `show_original` and stays out of tests (see **Typed questions**).
- Any other PDF goes through a general reader, and its questions stay **pending** until an administrator approves them.
- A repeat whose key gives a different answer loses its verified flag.
- Jobs are rows in PostgreSQL, so they survive a restart. Errors in the file itself are not retried. Other errors are, a limited number of times.

**Topics and book references** (`app/ingestion/linking.py`). Rules and search do this, not AI:

1. *Topic, read.* `topics_reviewed.json` holds about 2,800 questions whose topic was chosen by reading them, mostly those the rules below were unsure about.
2. *Topic, by rules.* For the rest, `topic_cues.txt` lists words for each topic. A word counts most in the question, less in the correct answer, least in a wrong option, and rare words count more. Similarity to the topic's name settles close calls.
3. *Place.* `ncert.psv` lists every section of the 79 NCERT chapters and the topics it teaches. Only passages from sections that teach the question's topic are compared, by meaning and by keywords.
4. *No match.* If the books have no section for the topic, the reference is the unit and page of the official syllabus.

**Question bank** (`app/ingestion/allen.py`). The four Allen books set maths with positioned letters and print a Hindi copy under each question. The reader rebuilds fractions, roots, indices and arrows, keeps the English part, and flags what it cannot rebuild with `show_original`. `lists/allen_bank.json` holds the units. The lists sit beside the code because a hosted server gets only the API folder and has to name every source. The answer keys are pictures, so they are typed into `allen_private.json`, with 25 questions typed by hand. That file is copyrighted material and stays out of the repository; without it the books are not imported. Chapter and topic come from `topics_reviewed.json`. These questions have `origin = "bank"` and no year (RankUp's have the year of their paper). Paper patterns, chapter weights, the papers list and the AI accuracy check use past papers only. A question found in both places stays in use as the past paper's.

**Typed questions** (`app/ingestion/repair.py`). Students never get the picture of a printed question. `show_original` means that the page could not be read reliably and nobody has compared the text with it yet. Such a question is unverified, so no test takes it. An entry in `corrections.json` under `text` with both `stem` and `options` was typed by hand from the page and turns the flag off; it can also name the `figures`. An administrator's approval turns it off too. Only administrators can open the printed page.

**RankUp chapters** (`app/ingestion/rankup.py`). 79 PDFs set by a program, so the font of each line says what it is. The answer key prints the option's letter and text, and the reader checks that they agree. `rankup.json` names, for every question, the copy that was already stored, or nothing if it is new. Repeats are linked to that copy. If the stored one is damaged, the first clean copy takes its place; if its answer is disputed, the copy stays linked, so the doubt cannot return to a test. A copy takes its topic and reference from the original. The command line links all files together at the end, because loading the books for each would take long. A file that is not in the list is stored as plain passages.

**Formula sheets** (`app/ingestion/formulas.py`). The same rules read 86 sheets. `formula_sheets.json` says which chapters each covers. Passages are stored as `knowledge_chunks` of kind `formula_sheet`, once per chapter, and each section is checked against the syllabus rules. An explanation gets the question's NCERT passage, the best formula passage of the chapter, one more NCERT passage and three similar questions.

**Mistakes in the copies** (`app/ingestion/repair.py`). `corrections.json` lists questions filed under the wrong chapter, damaged texts, questions withdrawn because something needed to answer them is missing, wrong answers in the publisher's key (`answers`), and questions whose two keys differ with nothing to settle it (`disputed`, kept out of tests). When an answer changes, its saved explanation is deleted and finished tests are marked again. Near-identical repeats are linked, so a test never contains both.

After editing any of these files, stop the website and run `python -m app.cli seed`, which also reloads the syllabus list.

**What is outside the syllabus.** A question is left out if its chapter or topic is not in the official text, if it matches a rule in `neet_2026.json`, or if it is on that file's list of questions read one by one. Topics asked in the 2024 to 2026 papers stay in.

**Syllabus versions.** `question_eligibility` stores, for each question and version, whether it may be used and why not. Adding NEET 2027 means copying the 2026 version, editing it, and activating it. Questions are never deleted when the syllabus changes.

## Finding sources

A query runs as a meaning search and a keyword search (BM25) at the same time. Both compare the query with every row that passes the filters, so nothing is missed the way an approximate index can: with about 14,000 rows that takes 14 to 21 ms. Reciprocal rank fusion merges the two lists, and a cross-encoder reorders the top results. Subject, chapter, year and syllabus filters apply inside the search, not after it. The context sent to the model is numbered, and each number maps to a stored citation. The model never writes a source name itself.

## Building a test

```mermaid
flowchart TD
  a[request_analyzer] --> b[syllabus_validator] --> c[blueprint_generator] --> d[pyq_selector]
  d -->|all slots filled| z[assembler]
  d -->|AI questions wanted| e[rag_retriever] --> f[question_generator] --> g[answer_solver] --> h[quality_evaluator] --> i[duplicate_detector] --> j[compliance_checker]
  j -->|failed slots, limited retries| e
  j -->|done| z
```

**The pattern** (`app/agents/pattern.py`) is counted from the bank, using only questions inside the active syllabus and only papers with at least 90 approved questions (`whole_papers`), so a new paper that is small or still being checked cannot change it:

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

**Second reading.** The right answer does not prove the working: of the first three explanations written in advance, one said that Al and Mg have the same number of electrons. So `tutor._write` lets the model read its explanation again, claim by claim and with the NCERT passages, before it is saved. A mistake is corrected once and read again. If one is left, the explanation is neither saved nor shown. `services/explain_ahead.py` does this for the whole bank in advance. It reads the search index from a copy, because the running site holds the original. When a question's answer changes, a listener on `Question.correct_answers` removes the AI explanation; one written by an administrator stays.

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

**Full screen and warnings.** The start button opens the test in full screen. `components/exam/guard.tsx` watches for leaving it, for a hidden tab or minimised window, and for another window in front. Each time it covers the question and gives one warning. The browser sends the running count to `POST /attempts/{id}/warnings`, so sending it twice is harmless, a reload does not clear it, and a warning given offline is sent later. The third one submits the test with the saved answers, and the result says why. Browsers open full screen only after a click or a key press. So after the three seconds the page tries by itself, and if the browser refuses, the question stays covered until the student clicks. Copying, dragging, the right-click menu and printing are off on the test screen.

## After a test

- **Mistake notebook.** The notebook is never edited directly. It is worked out from the student's answers in tests and in the notebook, so a corrected answer key corrects it too. A right answer moves a question from 1 to 3, 7 and 21 days, and after the last one it is learned. A wrong or guessed answer sends it back to 1 day. Days start at midnight in India. Questions outside the active syllabus, or in a test that is still running, are not shown.
- **What to study next.** For each chapter: marks lost per question over the last 30 questions seen, multiplied by the number of questions a NEET paper has from it. Few answers are pulled towards the student's average, so bad luck does not outrank a real weakness.
- **Time.** Slow means over twice the pace of the test. Rushed means wrong in under a third of it. The browser sends every choice in order, so a right answer that was changed can be found.
- **Reports.** A student can report only questions from their own tests, once at a time per question. Saving a correction closes the reports. Administrators do not see who reported.
- **Feedback.** The result page asks for a rating from 1 to 5, and optionally how hard the test was and what to improve. `test_feedback` keeps one row per finished test, and sending again replaces it. Administrators see the test and its marks with it, but not who wrote it.

## A new syllabus

`newsyllabus.py` copies the active version, puts the new official text in it and compares the two unit by unit, by counting each item. Units are matched by title, so new numbers do not matter. Topics whose words are gone are left out, and each removed item becomes a rule that keeps its past questions out. Nothing is let back in automatically, and the server refuses to activate a version that has unchecked units.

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
  USERS ||--o{ QUESTION_REPORTS : sends
  TEST_ATTEMPTS ||--o| TEST_FEEDBACK : "is rated in"
  USERS ||--o{ MISTAKES : "is learning"
  USERS ||--o{ MISTAKE_REVIEWS : "tries again"
  QUESTIONS ||--o{ QUESTION_REPORTS : "is reported in"
```

Also: `syllabus_topics`, `question_embeddings` (the search index: meaning vector, keyword weights and what searches filter by), `performance_analytics`, `ai_generation_logs`, `chat_messages`, `app_settings` and `admin_audit_logs`.

## Accounts

```mermaid
sequenceDiagram
  participant B as Browser
  participant W as Website (/identity)
  participant N as Neon Auth
  participant A as API
  B->>W: name, email, password
  W->>N: the same
  N-->>B: a code, by email
  B->>W: the code
  W->>N: the code
  N-->>B: a signed note (15 minutes)
  B->>A: the note
  A->>N: public key, kept for an hour
  A-->>B: our own session cookie
  B->>W: sign out of Neon
```

- **Neon Auth proves who someone is; the API decides what they may do.** The API accepts a note only if the signature, issuer, audience and expiry are right and the address is confirmed. Then it opens the same session as before, so blocking and signing out work as they always did. Neon's own session is dropped at once.
- **`/identity` is Neon's official Next.js handler.** It cannot live under `/api`, which goes to the Python server. It keeps Neon's cookies on this site's address, where browsers that refuse third-party cookies still accept them.
- **Nobody confirms an address under someone else's password.** Neon keeps the password of whoever used an address first, even if they never confirmed it. So the sign-up page tries the typed password before it asks for a code. If Neon refuses it, the owner sets a new one with a code, which shuts the other person out. See `lib/identity.ts`.
- **Accounts from before Neon Auth** were made without checking the address. When Neon has confirmed the owner, the account becomes theirs: the old password and open sessions stop working. Later sign-ins go by Neon's number for the person, not by the address.
- **The accounts from the settings stay outside Neon Auth.** Whoever can read the administrator's mailbox does not become the administrator. The sign-in page asks the API first, so the right administrator password is never sent to Neon.
- **Google** runs through Neon Auth. Neon joins it to an account with the same address only if that address was confirmed.
- **A new password** is set with a code from Settings or from the sign-in page, and ends every other session. Accounts outside Neon Auth use their current password instead.
- **The `users` table** keeps the address, Neon's number for the person (`neon_sub`), when Neon first confirmed the address (`email_verified_at`), the last way in (`sign_in_method`: password, email or google) and when (`last_login_at`). Neon's note does not name the way in, so the page reports it: it is for information and decides nothing. No password, Google token or photo from Neon is copied.
- **Data is kept apart** by `user_id` on every personal table, and each query filters on the signed-in account. A test gives one account a full history, then checks that a second one sees none of it and can open none of it. The browser drops everything in memory when the account changes, also when that happens in another tab.

## Security

- httpOnly, SameSite cookie with a signed token. The account is looked up on every request, so blocking one or changing its password works at once.
- Administrator rights are checked on the server for each endpoint. A test calls all of them as a student and expects a refusal.
- Uploads must really be PDFs, within a size limit, and are stored under generated names. URL imports accept only listed official hosts, obey robots.txt and do not follow redirects.
- Text from documents and students is passed to the model as data. Its output is parsed against a schema, and arithmetic is evaluated by a small parser that accepts nothing but numbers and operators.
- Production start-up refuses development passwords and secrets.

## Decisions worth knowing

| Decision | Reason |
|---|---|
| Jobs run inside the API process | One less service to run. With several processes, a PostgreSQL lock lets only one of them import |
| Each process works on 24 requests at a time, plus 12 for AI; the rest wait in line | Without this, 1,000 students at once left every database connection with a request that was itself waiting, and hundreds failed. See `app/core/places.py` |
| Each process keeps a 60-second copy of the question bank for building tests | Reading it all for every test was the slowest step when many students start together. Chosen questions are still checked in the database, so a removed one is never used |
| Eligibility is stored, not computed per query | Every search and test can filter on it cheaply, and an administrator can see why |
| Small local embedding model | Free, private, and measured as good enough: see [docs/AI_EVALUATION.md](docs/AI_EVALUATION.md) |
| 3D graphics are rendered in Blender ahead of time, not in the browser | Real reflections and shadows on any phone, with no 3D engine to download. The scenes are code, so they can be changed: see [design/README.md](design/README.md) |
| Formulas rebuilt by rules, not by a vision model | The same input always gives the same output, and nothing can be invented |
