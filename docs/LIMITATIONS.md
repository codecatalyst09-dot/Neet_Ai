# Known limitations

## Content and rights
- **The papers are not official copies.** All 37 come from PYQBox, a third party, and so do the answer keys. Administrators see this for each question; students are not told. Compare with NTA's final keys before relying on a disputed answer.
- **Rights are unresolved.** Page images carry PYQBox's watermark. Get permission before publishing or charging for them.
- **The DISHA "19 Previous Years" book is not loaded.** It is a copyrighted commercial book.
- **The Allen and RankUp question banks and the Unacademy formula sheets are copyrighted coaching material.** The PDFs stay on this computer and out of the repository. `publish` would copy the questions, their pictures and the sheets' text to a public website: get written permission from all three companies first.
- **The question bank has not been checked by a teacher.** Its answers come from the printed key, which was typed by hand from pictures and read twice. Every bank question that also appears in a past paper has the same answer there. Topics were chosen by the AI assistant that built this project.
- **35 past-paper answers were changed.** RankUp's key and PYQBox's key disagreed, and each case was worked out or checked in NCERT by the AI assistant that built this project, not by a teacher. The site says so next to each one, and `corrections.json` lists them. A mistake that both keys share would not have been noticed.
- RankUp prints formulas as plain text (x², H₂O), not as set maths, and its repeats of past questions were matched by comparing text and then by reading.
- **The formula sheets contain some misprints.** The model is told to check each formula and follow NCERT, but it can still miss one. Diagrams in the sheets are not used, and about ten formula lines that could not be read reliably were left out.
- **The NCERT books are copyrighted.** They stay on this computer and out of the repository. Students see only a book's name, section and page, but `publish` also copies the book text to the hosted database, where explanations use it. Check your rights before doing that.
- Some older papers are incomplete in the source. 31 questions are withdrawn because the copy is damaged, and 13 of those are replaced by a clean copy. 5 are kept out because the keys disagree. None of these are served in tests.
- About 411 questions are left out as outside the 2026 syllabus. Rules and one-by-one reading found them. No teacher has checked the list, so a few could still be wrong either way.
- **Topics and book references are not checked by a teacher.** In a sample, about 99 in 100 topics and about 95 in 100 book sections were right (see [AI evaluation](AI_EVALUATION.md)). About 145 questions refer to the syllabus page instead, because the books have no section for their topic.
- **The 2027 syllabus is not loaded, because it was not released by 29 December 2026.** The loader reads the layout of the 2026 PDF. A scan or a very different layout is refused, not guessed. It compares words, so a person must still check every changed unit.
- A topic shown during a test can be a small hint. It is hidden when its name matches an option.
- 115 questions whose layout does not convert reliably were typed by hand from the page, by the AI assistant that built this project, and compared with it. Clear misprints were put right, mostly from a second printed copy. Two need a teacher's decision: in `NEET_2013_PHY_033` options A and C mean the same, and in `NEET_2021_BOT_023` the first floral formula is missing from our copy.
- Diagrams, graphs and chemical structures are still pictures cut from the page, with the publisher's watermark. About 50 texts have a stray space after a hyphen ("cross- sectional").

## Exam engine
- **The warnings are a deterrent, not proctoring.** A web page cannot stop screenshots, a second device or a photo. Someone who changes the page with developer tools can get round the copy block and the full-screen rule.
- **Browsers don't let a page return to full screen by itself.** After three seconds the student usually has to click once. The question stays covered until then, and the clock keeps running.
- Closing or reloading the page is not a warning, because a crash or a lost connection looks the same. Staying away once for a long time is one warning.
- iPhones may not offer full screen to web pages. There the test runs normally, and switching apps still gives warnings.
- Difficulty is estimated from the text until enough students have answered a question. It is not an official rating.
- Chapter weights come from past papers. NTA publishes no chapter weightage.
- The kind of each question (statements, matching and so on) is recognised by rules, not by a person, so a few are labelled wrongly.
- Mocks follow the pattern of 2024 to 2026: over eight test mocks, each kind of question was within 2 points of its share, and difficulty within 7. A mock can only reuse questions that were really asked, so after many mocks some will repeat. A newly added paper counts towards the pattern once 90 of its questions are approved.

- The order of answers is recorded only from this version on. Older tests cannot show right answers that were changed.
- After one test, "What to study next" rests on about two questions a chapter. It gets more reliable with every test.
- The notebook sends no reminders. Students see what is due when they open the site.

## AI
- **AI only explains solutions.** Question writing is switched off (`AI_SCOPE=solutions`), and every test question comes from the past papers or the question bank.
- Explanations and follow-up answers are not checked by a person. An explanation is shown only if the model reaches the same answer as the key and a second reading by the same model finds no mistake in it. That catches many errors, not all of them. A model that has not passed the accuracy check carries a warning.
- Questions that depend on a picture get no AI explanation, because the model cannot see the picture. Students see only the answer.
- A small AI plan limits explanations. A new explanation takes 2 to 4 requests, because it is checked. On Groq's free plan (100 requests and 200,000 tokens a day) that is about 23 a day for all students together. Saved explanations cost nothing, see `python -m app.cli explain`.
- Reranking showed no measured benefit on our test and doubles search time. It is on because the specification asks for it. Set `RERANK_ENABLED=false` to turn it off.

## Security and operation
- **Codes and Google still use Neon's shared test sender and keys.** Neon allows them for building and testing, not for real students. Until you set your own, codes may be slow, land in spam or stop at Neon's limit, which it does not publish.
- **Signing up needs Neon Auth to be running.** If it stops, nobody can sign up, confirm an address or sign in with a Neon account. Open sessions, the administrator and accounts from before keep working.
- **The Allen books can't be imported from a copy of the repository alone.** Their PDFs, answer keys and 25 typed questions are copyrighted, so they stay on the owner's computer (`Question Bank/`, `data/syllabus/allen_private.json`). Keep your own backup of them.
- Neon answers "too many requests" after about five quick tries on one account. Seven different accounts in a row were fine; a whole class signing in at the same moment was not tried.
- Without `NEON_AUTH_BASE_URL`, addresses are not checked and a forgotten password can't be reset.
- An account cannot change its email address, be deleted by its owner, or be merged with another. The administrator's password comes from the settings.
- The shared student account (student@neet.ai) still has one history for everyone who uses it. In production it exists only if `STUDENT_PASSWORD` is set.
- Signing out clears the cookie, but the token itself stays valid until it expires (7 days). Blocking an account or changing its password does take effect at once.
- With several server processes, writing questions with AI (switched off) and the model's accuracy check run in the process that received the request. If that one stops, the work is marked as failed only when a process starts at least 15 minutes later.
- When more than a few students ask the AI for a new explanation at the same moment, some are told to try again in a minute. Saved explanations are not affected.
- On Vercel, imports and the accuracy check are switched off.
- **On Vercel:** new papers must be imported from a computer. Follow-up questions find sources by the question's stored vector and by keywords, because there is no embedding model there. Without `REDIS_URL`, the limit on wrong passwords is counted separately in each running copy.
- Never tested here: a real Vercel deployment (only a copy with the same settings and packages), writing through a database pooler (reading through Neon's works), Docker, a real Redis server, HTTPS, Safari and Firefox. 1,000 students at once were simulated on one laptop against the API only, not on real hosting: see [DEPLOYMENT.md](DEPLOYMENT.md#many-students-at-once). Tests used a Redis stand-in, real PostgreSQL and Chrome.
