# NEET AI

A practice platform for NEET UG. It builds full 180-question mocks and chapter tests only from past papers, in the pattern of the last three years, keeps them inside the official syllabus, runs them like the real exam, and shows which chapters cost the marks.

**What is in it:** 6,214 different questions from 37 papers (2002 to 2026), mapped to the official NMC NEET (UG) 2026 syllabus, with 6,141 usable in tests.

**Read first:** [known limitations](docs/LIMITATIONS.md). The papers and answer keys are third-party copies, and you need permission before publishing them.

## Run it on this computer

You need [uv](https://docs.astral.sh/uv/) and Node.js 22. No database to install: PostgreSQL and the search index start by themselves. [Tesseract](https://tesseract-ocr.github.io/) is needed only to read scanned PDFs.

```bash
cd apps/api && uv sync && uv run python -m app.cli seed   # once; add --limit 3 for a small sample
cd ../web && npm ci                                       # once
cd ../.. && node scripts/dev.mjs
```

Open http://localhost:3000.

| Account | Email | Password |
|---|---|---|
| Student | student@neet.ai | student123 |
| Administrator | admin@neet.ai | admin123 |

These are fixed for now and refused in production. Change them in `.env` (copy [.env.example](.env.example)).

## Connect a language model (optional)

Mocks, past papers, results, analytics and search all work without one. A model only explains solutions after a test and answers follow-up questions about them. It never writes test questions. Any OpenAI-compatible service works:

```bash
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=your-key
LLM_MODEL=your-model
```

Restart, sign in as administrator, open **AI model** and run the accuracy check. Explanations are saved for every student only after the model answers 80% of a sample of past questions correctly. Until then they carry a warning.

## Everyday commands

Run these in `apps/api` with `uv run`. Stop the API before the last three: the local search index allows one program at a time.

| Command | What it does |
|---|---|
| `python -m app.cli seed` | Load the syllabus and new papers from `Question Paper/`. Safe to repeat |
| `python -m app.cli migrate` | Update the database structure |
| `python -m app.cli reindex` | Rebuild the search index |
| `python -m app.cli eval-rag` | Measure search quality |
| `python -m app.cli eval-ai` | Measure the connected model |

## Tests

```bash
cd apps/api && uv run pytest -n 5 --dist loadfile          # real PostgreSQL, real papers
cd apps/web && npm run typecheck && npm run lint && npm test
cd apps/web && npm run e2e                                 # with both servers running
```

## Documents

| | |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | How it fits together, with diagrams |
| [design/README.md](design/README.md) | The look, the animation, and how to render the 3D graphics again |
| [docs/API.md](docs/API.md) | Every endpoint. Interactive version at `http://localhost:8000/api/docs` |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Vercel, Docker, HTTPS, backups |
| [docs/AI_EVALUATION.md](docs/AI_EVALUATION.md) | How good search and the AI model are, measured |
| [docs/LIMITATIONS.md](docs/LIMITATIONS.md) | What it does not do, and what is unproven |
| [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) | What is finished and what comes next |

NEET AI is not affiliated with NTA, NMC or PYQBox.
