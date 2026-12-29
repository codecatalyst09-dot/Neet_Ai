# Development progress

Last updated 29 December 2026.

## Phases

| Phase | State |
|---|---|
| 1. Foundation: repository, database, sign-in, layout | Done. Sign-in uses two fixed accounts, as asked |
| 2. Syllabus and past-paper import | Done: 37 papers, 6,284 questions |
| 3. Retrieval with citations | Done and measured |
| 4. Exam engine | Done |
| 5. Test-building agent (LangGraph, 10 named steps) | Done. Builds tests from past papers in the recent pattern. AI question writing is switched off, as asked |
| 6. Assistant | Done. Limited to explaining solutions, as asked |
| 7. Analytics | Done |
| 8. Administration | Done |
| Redesign of every page: 3D graphics from Blender, animation, new type and colours | Done |
| 9. Tests, Docker, documents | Done, except that the Docker files have never been run |

## Acceptance criteria

| # | Criterion | How it was checked |
|---|---|---|
| 1 | A full mock has exactly 180 questions | API and browser tests |
| 2 | 45 physics, 45 chemistry, 90 biology | API and browser tests |
| 3 | Every question belongs to the selected syllabus | API test on every question of a mock |
| 4 | Four options each | API test, and a database-wide check |
| 5 | A validated correct answer each | API test. "Validated" means agreed with the publisher's key; the keys are not NTA's |
| 6 | The timer works | API test with the server clock, browser test |
| 7 | Answers are saved | Browser test, including a lost connection and a reload |
| 8 | Submission works | API and browser tests, including submitting twice |
| 9 | Official marking: +4, −1, 0 | API tests, including dropped questions |
| 10 | Analytics are accurate | API tests that recompute the figures from the answers |
| 11 | The assistant cites sources | API tests with a scripted model. Checked in the browser with `gpt-oss-120b` |
| 12 | Uploads work | API tests, and a real upload in the browser |
| 13 | Nothing essential depends on made-up data | Production mode has no sample data. Everything shown comes from the database |

## Test results

Final run on 29 December 2026:

| Suite | Result |
|---|---|
| Backend: real PostgreSQL, ten real papers, scripted model | 207 passed |
| Web components | 38 passed |
| Browser: real API and data, Chrome (development server). The production build also passes | 7 passed |
| Types, lint, and database structure against the code | Clean |

Tried with a real model: an explanation and follow-up questions.

The Vercel setup was rehearsed on this computer: only the packages Vercel installs, no PDFs, the full question bank published to a separate PostgreSQL and a real Qdrant server, and the browser tests run through the same two routes as `vercel.json`. It has not been deployed yet.

## Next, in order

1. Run the Docker setup once on a computer that has Docker.
2. Have a teacher read a sample of the explanations written by the connected model.
3. Settle the rights to the papers, and compare the answers with NTA's final keys.
4. Replace the fixed accounts with registration, Google sign-in and password reset.
5. Add NCERT books, if you have the right to, so explanations can cite them.
6. Move imports and test building out of the API process, to allow more than one.
