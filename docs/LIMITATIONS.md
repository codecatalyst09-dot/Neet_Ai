# Known limitations

## Content and rights
- **The papers are not official copies.** All 37 come from PYQBox, a third party, and so do the answer keys. The app says so next to every question. Compare with NTA's final keys before relying on a disputed answer.
- **Rights are unresolved.** Page images carry PYQBox's watermark. Get permission before publishing or charging for them.
- **The DISHA "19 Previous Years" book is not loaded.** It is a copyrighted commercial book.
- **There are no NCERT books in the library**, so nothing is claimed to come from NCERT. An administrator can upload them if you have the right to.
- Some older papers are incomplete in the source. 143 of 6,284 questions are outside the 2026 syllabus or cannot be used, and 4 have a conflicting or unconfirmed answer; none of these are served in tests.
- Some questions are shown as pictures because their layout does not convert reliably to text. About 50 texts have a stray space after a hyphen ("cross- sectional").

## Exam engine
- Difficulty is estimated from the text until enough students have answered a question. It is not an official rating.
- Chapter weights come from past papers. NTA publishes no chapter weightage.
- The kind of each question (statements, matching and so on) is recognised by rules, not by a person, so a few are labelled wrongly.
- Mocks follow the pattern of 2024 to 2026: over eight test mocks, each kind of question was within 2 points of its share, and difficulty within 7. A mock can only reuse questions that were really asked, so after many mocks some will repeat.

## AI
- **AI only explains solutions.** Question writing is switched off (`AI_SCOPE=solutions`), and every test question comes from the past papers.
- Explanations and follow-up answers are not checked by a person. An explanation is shown only if the model reaches the same answer as the key, but its reasoning can still be wrong. A model that has not passed the accuracy check carries a warning.
- Questions that depend on a picture get no AI explanation, because the model cannot see the picture. They link to the publisher's solution.
- A small AI plan limits explanations. At 100 requests a day, all students together get about 100 new explanations or follow-up answers. Saved explanations cost nothing.
- Reranking showed no measured benefit on our test and doubles search time. It is on because the specification asks for it. Set `RERANK_ENABLED=false` to turn it off.

## Security and operation
- **Two fixed accounts.** There is no registration, Google sign-in or password reset yet. Everyone using the student account shares one history.
- Signing out clears the cookie, but the token itself stays valid until it expires (7 days). Blocking an account does take effect at once.
- The API must run as a single process, except on Vercel, where imports and the accuracy check are switched off.
- **On Vercel:** new papers must be imported from a computer. Follow-up questions find sources by the question's stored vector and by keywords, because there is no embedding model there. Without `REDIS_URL`, the limit on wrong passwords is counted separately in each running copy.
- Never tested here: a real Vercel deployment (only a copy with the same settings and packages), a database behind a pooler, Docker, a real Redis server, HTTPS, Safari and Firefox, and load from many students at once. Tests used embedded Qdrant, a Redis stand-in, real PostgreSQL and Chrome.
