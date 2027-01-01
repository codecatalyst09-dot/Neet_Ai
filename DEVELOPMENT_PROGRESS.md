# Development progress

Last updated 31 December 2026.

## Phases

| Phase | State |
|---|---|
| 1. Foundation: repository, database, sign-in, layout | Done |
| 2. Syllabus and past-paper import | Done: 37 papers, 6,284 questions |
| Topics and NCERT references for every question, stricter syllabus check | Done and measured, see [docs/AI_EVALUATION.md](docs/AI_EVALUATION.md) |
| 3. Retrieval with citations | Done and measured |
| 4. Exam engine | Done |
| 5. Test-building agent (LangGraph, 10 named steps) | Done. Builds tests from past papers in the recent pattern. AI question writing is switched off, as asked |
| 6. Assistant | Done. Limited to explaining solutions, as asked |
| 7. Analytics | Done |
| 8. Administration | Done |
| Redesign of every page: 3D graphics from Blender, animation, new type and colours | Done |
| Mistake reports, mistake notebook, what to study next, time analysis, loading a new syllabus | Done. The 2027 syllabus itself is not released yet, so the loader was tested with an edited copy of the 2026 PDF |
| Feedback after every test, and a page where administrators read it | Done |
| Accounts: sign-up with a code by email, Google, forgotten password, separate data | Done with Neon Auth. A real mail and a complete Google sign-in still have to be tried by a person |
| Allen question bank: 700 questions with the printed keys, by chapter, topic and NCERT section. Own page, and a choice of source for every test | Done. 652 usable, 29 outside the syllabus, 19 repeats of past papers |
| RankUp chapters: 4,170 past questions with answers, matched to the stored ones, the books and the syllabus | Done. 199 in use (186 new, 13 replacing damaged copies), 54 new ones outside the syllabus, 3,917 repeats. 35 wrong past-paper answers corrected |
| Unacademy formula sheets: 86 sheets, filed by chapter, used in explanations | Done. Sections outside the syllabus are stored but not used |
| Test opens in full screen, warnings for leaving it, automatic submission at the third, no copying | Done. Checked in a real Chrome window, including minimising it |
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

Final run on 1 January 2027:

| Suite | Result |
|---|---|
| Backend: real PostgreSQL, ten real papers, scripted model | 372 passed |
| Web components | 81 passed |
| Browser: production build, a copy of the real data, Chrome | 13 passed, over several runs; the sign-up form without Neon Auth was not rerun |
| Types, web lint, and database structure against the code | Clean |
| Python lint (ruff 0.17.8, default rules) | 125 suggestions, not applied. Nearly all are style; the 31 that can point to a bug (B023) were read and are false alarms |

Tried with a real model: explanations, including four question-bank questions with the chapter's formula sheet, and follow-up questions. All four agreed with the printed key.

The Vercel setup was rehearsed on this computer: only the packages Vercel installs, no PDFs, the full question bank published to a separate PostgreSQL (and, at that time, a Qdrant server), and the browser tests run through the same two routes as `vercel.json`. It has not been deployed yet.

Search moved from Qdrant into PostgreSQL (31 December 2026), so one database holds everything:

| Same test before and after | Qdrant | PostgreSQL |
|---|---|---|
| 300 searches, scores compared place by place | | Equal; only exact ties changed order |
| Right chapter first, combined search | 80.7% | 80.7% |
| Right chapter first, combined search and reranking | 78.3% | 78.3% |
| Chapter predicted correctly | 80.7% | 80.7% |
| One keyword search / one meaning search | about 350 ms | 21 ms / 14 ms |

Qdrant ran embedded in Python here, which is slow, so the times say nothing about a Qdrant server.

Neon (31 December 2026): the project is linked. The questions, search index, accounts, results and pictures were copied to it, and every table was compared row by row. Neon's tools added a `package-lock.json` to the root, which made Next.js build into a different folder than the Dockerfile reads, so `next.config.ts` now names the app's own folder as its root outside Vercel. Afterwards the build, types, web lint and the 12 Vercel tests passed; the 69 web tests passed just before that change.

Neon Auth (31 December 2026): the browser tests use a small stand-in for it, because the real one mails its codes; the older sign-up without Neon is skipped there and covered by the server and page tests. The same pages were then tried against the real service with throwaway `example.com` accounts, deleted afterwards: sign-up, wrong and right code, sign-in, a new password by code, and the Google button up to Google's own page. Those accounts have no mailbox, so the test put a code it knew into Neon's table. **Still unproven:** that a mail arrives, and a complete Google sign-in.

## Next, in order

1. Load the official 2027 syllabus when NTA or NMC releases it, and check each change.
2. Run the Docker setup once on a computer that has Docker.
3. Save explanations for the whole bank (`python -m app.cli explain`). It needs a paid AI plan: the free one manages about 23 a day of about 5,800. Have a teacher read a sample.
4. Settle the rights to the papers, the Allen and RankUp question banks and the Unacademy sheets, and compare the answers with NTA's final keys.
5. Sign up once with a real address and once with Google. Before real students: your own mail sender and Google keys in Neon Auth (docs/DEPLOYMENT.md).
6. Repeat the load measurement on the real hosting before inviting many students.
