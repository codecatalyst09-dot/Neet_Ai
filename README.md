# NEET AI

A practice website for the NEET UG exam. Students take full 180-question mocks and shorter tests made **only from real past papers and a coaching question bank**, under exam conditions. AI never writes a question. Afterwards they see their marks, their weak chapters and what to study next.

This page explains the whole project. No programming knowledge is needed for parts 1 to 6.

**Contents**

1. [The project in one minute](#1-the-project-in-one-minute)
2. [What a student can do](#2-what-a-student-can-do)
3. [What happens during a test](#3-what-happens-during-a-test)
4. [What an administrator can do](#4-what-an-administrator-can-do)
5. [Where the questions come from](#5-where-the-questions-come-from)
6. [What the AI does, and does not do](#6-what-the-ai-does-and-does-not-do)
7. [Run it on your computer](#7-run-it-on-your-computer)
8. [Settings](#8-settings)
9. [Everyday tasks](#9-everyday-tasks)
10. [How it is built](#10-how-it-is-built)
11. [Put it online](#11-put-it-online)
12. [Check that everything works](#12-check-that-everything-works)
13. [When something goes wrong](#13-when-something-goes-wrong)
14. [What it cannot do yet](#14-what-it-cannot-do-yet)
15. [More documents](#15-more-documents)

---

## 1. The project in one minute

| Question | Answer |
|---|---|
| Who is it for? | NEET UG students, and an administrator who looks after the question bank |
| How many questions? | 7,071 different ones: 6,150 from 37 past papers, 2002 to 2026, 681 more from the Allen question bank and 240 more from RankUp. 6,640 are used in tests |
| Which syllabus? | The official NEET (UG) 2026 syllabus from NMC. The 2027 one can be loaded when it is released |
| Which books? | 79 chapters of the NCERT books for classes 11 and 12, used to show where each topic is taught, and 86 chapter-wise formula sheets, used in explanations |
| Does AI write the questions? | No. AI only explains solutions after a test |
| Does it need AI to work? | No. Only the explanations need it |
| Is it online? | Not yet. It runs on one computer, and is prepared for hosting |

A student's path through the site:

```mermaid
flowchart LR
  A[Create an account] --> B[Choose a test]
  B --> C[Take it in full screen]
  C --> D[See marks and mistakes]
  D --> E[Mistake notebook and<br/>what to study next]
  E --> B
```

## 2. What a student can do

| Page | What it is for |
|---|---|
| **Dashboard** | Average marks, accuracy by subject, weakest chapters, and a button to continue a running test |
| **Tests** | All of the student's tests, and **New test** to create one |
| **Mistake notebook** | Questions answered wrongly or by guessing. They come back after 1, 3, 7 and 21 days until they are learned |
| **Previous papers** | Any past paper as a timed test |
| **Question bank** | The Allen and RankUp questions, chapter by chapter, with the syllabus unit, NCERT chapter and formula sheet of each. **Practise** starts a test from one chapter |
| **Progress** | Marks over time, accuracy by difficulty, whether rushing costs marks, and every chapter's priority |
| **Paper pattern** | What NEET really asks: questions per chapter, kinds of question and difficulty |
| **Syllabus** | The official syllabus, and what is not in it |
| **Settings** | Name, exam year, target score, theme and password |

**Kinds of test**

| Kind | What it contains |
|---|---|
| Full mock | 180 questions in 3 hours: 45 physics, 45 chemistry, 90 biology. It follows the pattern of recent papers |
| Subject | One subject, all chapters |
| Chapter | One or more chapters |
| Topic | One topic inside a chapter |
| Custom | The student's own mix of subjects and difficulty |
| Adaptive | More questions from the student's weak chapters |

For each kind, the student chooses where questions come from: past papers, the question bank, or both.

**Marks** follow NEET: +4 for a right answer, −1 for a wrong one, 0 for a blank. A full mock is out of 720.

**The result page** shows the marks, every question with the correct answer and its source paper, the chapters that cost marks, where time was lost, and what to study next with the NCERT section and page. Students can also report a mistake in a question and later see the outcome. After every test they are asked for a rating, how hard it was, and what to improve.

**Accounts.** Students sign up with a name, an email address and a password, or with Google. Each account sees only its own tests, marks and notebook. Neon Auth sends a code to the address, and the account opens only with that code. The same kind of code sets a new password when the old one is forgotten.

## 3. What happens during a test

- **Full screen.** The test opens in full screen when the student presses **Start the test**, if the browser allows it.
- **Warnings.** Leaving full screen, minimising, switching tab or opening another window gives a warning and hides the question. After 3 seconds the page tries to go back to full screen. Browsers usually want one click for that.
- **Third warning.** The test is submitted by itself, with the answers given so far. The result page says why.
- **No copying.** Selecting, copying, right-clicking, dragging and printing are off.
- **Nothing is lost.** Every answer is saved at once. If the internet drops, answers wait on the device and are sent later. After a reload the student continues where they were.
- **Fair time.** The server's clock decides when time is up, so changing the computer's clock does not help. At zero the test submits itself.
- **No answers leak.** Correct answers and explanations are sent to the browser only after the test is submitted.

These rules discourage cheating. They cannot stop a screenshot, a photo or a second device.

## 4. What an administrator can do

| Page | What it is for |
|---|---|
| **Overview** | Numbers for the whole site, and anything that needs attention |
| **Documents** | Upload papers and books as PDF, and watch them being read |
| **Questions** | Search, correct, approve or remove questions |
| **Reported mistakes** | Reports from students. Correcting the question closes them and marks finished tests again |
| **Student feedback** | Ratings and comments on finished tests, without names |
| **Syllabus versions** | Load a new official syllabus, compare it with the old one, and make it active |
| **AI model** | See which model is connected, test it, and run its accuracy check |
| **Users** | See accounts and block one. Administrators see how many tests someone finished, not their answers |
| **Audit log** | Every change an administrator made |

## 5. Where the questions come from

```mermaid
flowchart LR
  P[Past papers and<br/>question bank, PDF] --> R[Read text, formulas<br/>and pictures]
  R --> C[Check: 4 options,<br/>an answer, no repeats]
  C --> T[Find the topic and<br/>the NCERT section]
  T --> S{Inside the<br/>2026 syllabus?}
  S -->|yes| B[(Question bank)]
  S -->|no| X[Kept, but never<br/>used in a test]
```

- **Papers.** 37 papers from PYQBox, a third party. They are not official NTA copies, and neither are their answer keys. Administrators see this for each question; students are not told.
- **Question bank.** 700 questions from four Allen books: Physics 200, Chemistry 200, Botany 158, Zoology 142. Answers come from the key printed in each book. Every question was read once to choose its chapter and topic. 19 of them repeat a past paper, so they are stored but not used twice.
- **RankUp chapters.** 4,170 past questions in 79 chapter files, each with a printed answer. 3,930 were already here, so they are stored but not used twice. 240 are new, about half of them from the Gujarati NEET 2017 paper. 13 clean copies also replace damaged past questions. Comparing the two answer keys showed 35 wrong answers in the past papers, which are now corrected.
- **Syllabus.** Every question is checked against the official text. 411 questions are left out because their topic is no longer in it.
- **Damaged questions.** 20 more are left out because the copy is damaged or the answer keys disagree.
- **Books.** Each question names its topic, and more than nine in ten name the NCERT section and page that teach it. Students see the place, not the text of the book.
- **Formula sheets.** 86 sheets from Unacademy, cut into passages and filed under their chapters. The AI explanation gets the best matching one. Sections and whole sheets on dropped topics, such as Polymers, are stored but not used.
- **Pictures.** Students always see typed questions. Pictures are used only for diagrams, graphs and structures. A question that cannot be turned into text reliably stays out of tests until someone types it or an administrator approves its text.

Rules and searching do this work, not AI, so the same paper always gives the same result.

## 6. What the AI does, and does not do

| AI does | AI does not |
|---|---|
| Explain a solution when a student clicks **Explain** after a test | Write questions for tests |
| Answer follow-up questions about that one question | Chat about anything else |
| Use the matching NCERT passage and formula sheet, and name them as the source | Decide marks or change the answer key |

**How an explanation is made.** The model gets the question, the answer key, the matching book passage and the best passage of the chapter's formula sheet. The sheets contain a few misprints, so the model is told to check each formula and to follow NCERT where they differ. It works the answer out itself. If its answer differs from the key, the student sees a notice instead of a made-up reason.

**When it is saved.** Three things must be true: the model has passed its accuracy check (80% of a sample of real past questions), its answer matches the key, and a **second reading** of every claim finds no mistake. If the second reading finds one, the model corrects the explanation once and it is read again. If it is still wrong, nobody sees it. A saved explanation costs nothing to show again. If an administrator changes the question or its answer, the AI explanation is removed.

**Saving explanations in advance.** From `apps/api`, run `python -m app.cli explain`. It starts with the newest papers, can run while the site is open, stops at the AI plan's daily limit, and goes on where it stopped when you run it again. Add `--limit 20` for only 20 questions. At the end it lists questions where the model disagreed with the key: check those by hand.

**What one click uses**, measured with `gpt-oss-120b` on a few examples:

| Click | Requests | Tokens, about |
|---|---|---|
| Explain, first time, with the second reading | 2 to 4 | 8,500 |
| Explain, already saved | 0 | 0 |
| A follow-up question | 1 | 1,420 |

Questions with pictures get no AI explanation, because the model cannot see them.

Code for writing new questions exists but is switched off (`AI_SCOPE=solutions`), has no page on the site, and its quality is unproven. See [AI evaluation](docs/AI_EVALUATION.md).

## 7. Run it on your computer

**You need**

- [uv](https://docs.astral.sh/uv/), which installs Python and its packages
- [Node.js](https://nodejs.org/) 22
- The PDFs. **Papers and books are not in this repository, for copyright reasons.** Put papers in a folder called `Question Paper`, with names like `neet-2026-question-paper.pdf`. Put NCERT chapters in `Books`, with the file names NCERT gives them, such as `kebo101.pdf`. Without papers there are no questions. The Allen books and the RankUp chapters go in `Question Bank` and the formula sheets in `Formula sheet`, with the file names they came with
- [Tesseract](https://tesseract-ocr.github.io/), only to read scanned PDFs

No database has to be installed. It starts by itself.

**First time only.** Loading the papers takes 10 to 20 minutes.

```bash
cd apps/api
uv sync
uv run python -m app.cli seed
cd ../web
npm ci
cd ../..
```

To try it with a few papers first, use `seed --limit 3`.

**Every time**, from the main folder:

```bash
node scripts/dev.mjs
```

Open http://localhost:3000. Press `Ctrl+C` in that window to stop.

**Accounts for development**

| Account | Email | Password |
|---|---|---|
| Student | student@neet.ai | student123 |
| Administrator | admin@neet.ai | admin123 |

These work only on your own computer: the online version refuses these passwords. Everyone else signs up at http://localhost:3000/signup.

## 8. Settings

Settings live in a file called `.env` in the main folder. Copy [.env.example](.env.example) to `.env` and fill in what you need. Restart the site after a change.

**Never share `.env` or put it on GitHub.** It holds your secret keys. Git already ignores it.

| Setting | What it is for | Needed? |
|---|---|---|
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | The AI that explains solutions | Only for explanations |
| `NEON_AUTH_BASE_URL`, `NEON_AUTH_JWKS_URL` | Codes by email, forgotten passwords and the Google button | Only for these |
| `ADMIN_PASSWORD`, `JWT_SECRET` | The administrator's password, and the key that protects sign-ins | Online only |
| `DATABASE_URL` | A PostgreSQL database on another server | Online only |
| `CLOUD_DATABASE_URL` | Where `publish` copies the question bank | Only when going online |

**Connect an AI model.** Any service with an OpenAI-compatible address works. For Groq:

```env
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=your-key
LLM_MODEL=openai/gpt-oss-120b
LLM_MAX_CONCURRENCY=1
```

Then sign in as administrator, open **AI model** and run the accuracy check. It uses 30 requests.

### Accounts, codes by email and Google

[Neon Auth](https://neon.com/docs/auth/overview) does this part. Turn it on for your Neon project, then put its two addresses in `.env`:

```env
NEON_AUTH_BASE_URL=https://ep-….neonauth.….aws.neon.tech/neondb/auth
NEON_AUTH_JWKS_URL=https://ep-….neonauth.….aws.neon.tech/neondb/auth/.well-known/jwks.json
```

In Neon's settings, keep **Verify at sign-up** on, with the method *verification code*. On your own computer nothing else is needed: Neon lends a mail sender and Google keys for testing.

- The administrator still signs in with the password from the settings. Neon Auth can never open that account.
- Accounts made before keep their password. When their owner confirms the address with a code or Google, the account and its tests move over and the old password stops working.
- Without these settings, students can still make an account with a password. Then nobody checks the address and there is no Google button.

Before real students sign up, see "Before real students use it" in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## 9. Everyday tasks

**Add a paper.** For a PYQBox paper, put the PDF in `Question Paper`, stop the site and run `seed`. The file name must start with `neet-`. Upload any other PDF on the **Documents** page. Its questions wait until an administrator approves them.

**Load a new syllabus**, for example NEET 2027:

1. As administrator, open **Syllabus versions** and choose **Load a new PDF**. Use the official file from NTA or NMC.
2. The page lists every unit that changed. Anything taken out is blocked at once. Anything left out last year stays out until you tick it.
3. Check each changed unit against the PDF and tick it. Only then can you make the version active.

Students keep the current syllabus until step 3 is finished.

**Commands.** Run them in `apps/api`, with `uv run` in front. Stop the site before `seed` and `link`, because they change many questions at once. The others can run while it is open.

| Command | What it does |
|---|---|
| `python -m app.cli seed` | Loads the syllabus, new papers, new book chapters, the question bank and the formula sheets. Safe to repeat |
| `python -m app.cli link` | Works out topics and book references again, after editing `data/syllabus` |
| `python -m app.cli migrate` | Updates the database structure after a code update |
| `python -m app.cli reindex` | Rebuilds the search index |
| `python -m app.cli publish` | Copies the question bank, search index, accounts and results to an empty online database. Later runs only add pictures |
| `python -m app.cli explain` | Writes and saves explanations before students ask. It uses the AI plan's requests |
| `python -m app.cli eval-rag` | Measures how well the search finds the right chapter |
| `python -m app.cli eval-ai` | Measures the connected AI model. It uses its requests |

## 10. How it is built

```mermaid
flowchart LR
  B[Student's browser] --> W[Website<br/>Next.js]
  W --> A[Server<br/>Python, FastAPI]
  A --> P[(PostgreSQL<br/>questions, accounts, results,<br/>search index)]
  A -.only to explain.-> L[AI model]
```

| Part | Job | Made with |
|---|---|---|
| Website | Everything people see | Next.js, React, TypeScript, Tailwind CSS |
| Server | Sign-in, tests, marks, reading PDFs | Python, FastAPI |
| Database | Keeps everything that matters | PostgreSQL |
| Search index | Finds the book passage or past question that fits. It can always be rebuilt | PostgreSQL with pgvector |
| Test builder | Picks questions step by step to match the pattern | LangGraph |
| 3D pictures | Made in advance, so phones stay fast | Blender |

**What RAG means here.** RAG stands for *retrieval-augmented generation*. Before the AI explains anything, the server finds the matching NCERT passage, the chapter's formula sheet and similar questions and gives them to the model. The explanation then rests on your books and not only on the model's memory.

**Folders**

| Folder | Contents |
|---|---|
| `apps/web` | The website. Pages are in `app`, building blocks in `components` |
| `apps/web/components/exam` | The test screen, including full screen and warnings |
| `apps/api/app/api` | The addresses the website calls |
| `apps/api/app/services` | Tests and marking, accounts, notebook, explanations, publishing |
| `apps/api/app/ingestion` | Reading papers, books, the question bank, formula sheets and the syllabus |
| `apps/api/app/agents` | Building tests, and the AI accuracy check |
| `apps/api/app/rag` | Search |
| `apps/api/app/analytics` | Weak chapters and what to study next |
| `apps/api/alembic` | Changes to the database structure, in order |
| `data/syllabus` | Chapters, topics, NCERT sections, question-bank answer keys, formula-sheet chapters and corrections, as plain files |
| `packages/shared-types` | Descriptions of data used by the website |
| `docs`, `design` | More documents, and the 3D scenes |
| `scripts` | Start the site, and write the API document |
| `Question Paper`, `Books`, `Question Bank`, `Formula sheet` | Your PDFs. Only on your computer |
| `.local` | The database, search index and pictures on your computer. **Do not delete it: it holds the accounts and results** |

**Security**

- Passwords are stored only in scrambled form, which cannot be read back.
- Repeated wrong passwords are slowed down.
- Each request checks who is signed in, and administrator pages are checked on the server.
- Secret keys never reach the browser.

[ARCHITECTURE.md](ARCHITECTURE.md) has the details, with more diagrams.

## 11. Put it online

It is prepared for these, but **has not been put online yet**:

| Way | Good to know |
|---|---|
| **Vercel**, with a hosted PostgreSQL (such as Neon) | Can start on free plans. Vercel's free plan is only for non-commercial use. New papers are still added from your computer |
| **One server with Docker** | Everything in one place. The Docker files have never been run |

Follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Before real students use it, get permission for the papers, publish a privacy policy, and set up backups.

## 12. Check that everything works

```bash
cd apps/api && uv run pytest -n 5 --dist loadfile      # the server, with real papers
cd apps/web && npm run typecheck && npm run lint && npm test
cd apps/web && npm run e2e                             # a real browser, while the site is running
```

Use the server command exactly as written. Without `-n 5 --dist loadfile` all tests share one database, and a few fail because others changed its questions.

`npm run e2e` creates real tests and an account in the database it runs against. Use a copy, not the site your students use.

The latest results are in [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md).

## 13. When something goes wrong

| What you see | What to do |
|---|---|
| The site does not open | Check that the window with `node scripts/dev.mjs` is still running, and read its last lines |
| "Install first" | Do the first-time steps in part 7 |
| An error about a missing column or table | Start with `node scripts/dev.mjs`, which updates the database first, or run `python -m app.cli migrate` |
| No questions in the bank | Put the papers in `Question Paper` and run `seed` |
| No Google button and no code by email | Fill in `NEON_AUTH_BASE_URL` and restart |
| The code does not arrive | Look in the spam folder, then use **Send a new code**. Neon's shared sender has a limit |
| Explanations stop during the day | The AI plan's daily limit is used up. Saved explanations still open |
| "Click anywhere to go back to the test" | Normal. Browsers want a click before full screen |
| A student forgot the password | **Forgot your password?** on the sign-in page sends a code |

To check the server, open http://localhost:3000/api/health. It should say `ok` three times.

## 14. What it cannot do yet

- The papers and keys are third-party copies. **Get permission before publishing or charging for them.**
- No teacher has checked the topics, the list of left-out questions or the AI explanations.
- The 2027 syllabus is not loaded, because it was not released by 29 December 2026.
- Codes come from Neon's shared test sender, and Google uses Neon's shared test keys. Both need your own before real students sign up.
- It has not been tested online, with Docker, on a real phone, or with many students at once. 1,000 students were only simulated, on one laptop.

The full list is in [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

## 15. More documents

| Document | What it covers |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | How it works inside, for developers |
| [docs/API.md](docs/API.md) | Every server address. Interactive version: http://localhost:8000/api/docs |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Going online, HTTPS and backups |
| [docs/AI_EVALUATION.md](docs/AI_EVALUATION.md) | How good the search and the AI are, measured |
| [docs/LIMITATIONS.md](docs/LIMITATIONS.md) | Known limits |
| [design/README.md](design/README.md) | Colours, fonts, animation and the 3D pictures |
| [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) | What is finished and what comes next |

NEET AI is not affiliated with NTA, NMC, NCERT, PYQBox, Allen, RankUp or Unacademy.
