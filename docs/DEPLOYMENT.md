# Deployment

> The Docker files were written on a computer without Docker, so they have **not been run**. The image tags exist, every Python package has a Linux build, and the web build was tested outside Docker. Expect to fix small things on the first run.

## On Vercel

`vercel.json` deploys one project with two services on one address:

| Service | Folder | Public path |
|---|---|---|
| `api` | `apps/api` (FastAPI) | `/api/...` |
| `web` | `apps/web` (Next.js) | everything else |

There are no service bindings, because neither service calls the other from its server. The browser calls `/api` directly.

Vercel stops functions between requests and keeps no files, so your computer stays the place where papers are imported:

| On your computer | On Vercel |
|---|---|
| Importing PDFs, the model accuracy check, making pictures and search vectors | Sign-in, tests, results, AI explanations, editing questions and the syllabus |

**1. Create the storage.** You need a PostgreSQL database with at least 300 MB free (for example Neon, from the project's Storage tab) and a Qdrant cluster (for example Qdrant Cloud). The question bank and its pictures take about 160 MB.

**2. Copy the question bank to it.** In `.env` on your computer, set `CLOUD_DATABASE_URL`, `CLOUD_QDRANT_URL` and `CLOUD_QDRANT_API_KEY`, then:

```bash
cd apps/api && uv run python -m app.cli publish
```

It copies the questions, accounts and results, stores every question picture, and builds the search index. It took 4 minutes to a server on the same computer; over the internet expect longer. If it stops, run it again. Once the hosted database has content, `publish` never changes its accounts, results or questions: it only adds missing pictures and rebuilds the index. Run the model accuracy check before the first publish, because its result is copied too.

**3. Add the environment variables** in the Vercel project settings:

```env
DATABASE_URL=         # the Neon integration sets this itself; its pooled address is fine
QDRANT_URL=
QDRANT_API_KEY=
JWT_SECRET=           # openssl rand -hex 32
STUDENT_PASSWORD=
ADMIN_PASSWORD=
LLM_BASE_URL=
LLM_MODEL=
LLM_API_KEY=
LLM_MAX_CONCURRENCY=1
REDIS_URL=            # optional: without it each running copy counts wrong passwords separately
```

Do not set `API_URL`, `APP_ENV` or `VERCEL`. The API refuses to start with a missing database, a missing index or a development password.

**4. Deploy**, then open `/api/health`. It should report `ok` for the database and the vector store. Choose a function region near the database.

**Adding papers later.** Set `DATABASE_URL`, `QDRANT_URL` and `QDRANT_API_KEY` to the hosted values for one command, `uv run python -m app.cli seed`, then run `publish` to add the new pictures. The same goes for database changes after an update: run `migrate` with the hosted `DATABASE_URL` before deploying.

**Size.** Vercel installs with `uv sync --no-dev`, which leaves out the `local` package group (PDF tools and the embedding model). That keeps the function near 180 MB. Above 225 MB, Vercel installs packages again at every cold start. Add anything heavy to the `local` group.

## With Docker Compose

You need Docker with Compose 2.24 or newer, about 6 GB of disk, and 2 GB of memory for the API.

1. Copy `.env.example` to `.env` and set `JWT_SECRET`, `POSTGRES_PASSWORD`, `QDRANT_API_KEY`, `STUDENT_PASSWORD` and `ADMIN_PASSWORD`. Use `openssl rand -hex 32` for the first three. Compose refuses to start without them, and the API refuses the development passwords.
2. Put the PYQBox papers in `Question Paper/`. The folder is mounted read-only and never copied into an image.
3. Start everything, then load the syllabus and the papers. The first load downloads the embedding model (about 130 MB) and takes 10 to 20 minutes.

```bash
docker compose up -d --build
docker compose exec api python -m app.cli seed
```

4. Open http://localhost:3000. `seed` is safe to run again: it skips papers that are already loaded.

### A public address

The session cookie is marked `Secure`, so any address other than `localhost` needs HTTPS. Point your domain at the server, open ports 80 and 443, set `SITE_ADDRESS=neet.example.com` and `WEB_ORIGIN=https://neet.example.com`, then:

```bash
docker compose --profile https up -d
```

Caddy gets the certificate. If you use your own proxy instead, it must **replace** the `X-Forwarded-For` header visitors send. Otherwise someone guessing passwords can avoid the limit by changing that header.

### Before real students use it

- Replace the two configured accounts with real sign-in. The current sign-in was a deliberate temporary choice.
- Get permission for the question papers. See [LIMITATIONS.md](LIMITATIONS.md).
- Choose a language model and run its accuracy check on the **AI model** admin page.
- Set up backups (below) and test restoring one.

## Without Docker

Provide PostgreSQL 14+, Qdrant and optionally Redis, and set `DATABASE_URL`, `QDRANT_URL` and `REDIS_URL`.

```bash
cd apps/api && uv sync --no-dev --group local && APP_ENV=production .venv/bin/python -m app.cli migrate
APP_ENV=production .venv/bin/uvicorn app.main:app --port 8000

cd apps/web && npm ci && API_URL=http://127.0.0.1:8000 npm run build
mkdir -p .next/standalone/.next/static && cp -r .next/static/. .next/standalone/.next/static/
PORT=3000 node .next/standalone/server.js
```

`API_URL` is read when the web app is **built**, not when it starts. Scanned PDFs need Tesseract on the server.

## Running it

| Task | How |
|---|---|
| Health | `GET /api/health` returns 503 when PostgreSQL or Qdrant is down |
| Update | `git pull && docker compose up -d --build`. Migrations run when the API starts |
| Backup | `docker compose exec postgres pg_dump -U neet -Fc neet > neet.dump`, plus the `data` volume (uploaded PDFs) and `Question Paper/` |
| Rebuild the search index | `docker compose exec api python -m app.cli reindex`. The index is always rebuilt from PostgreSQL, so it needs no backup |
| New syllabus year | Admin, **Syllabus versions**: copy the current one, edit what changed, then make it active |
| Logs | `docker compose logs api`. One line per request with status, time and request ID |

**Run one API process.** Imports and test building run inside it, and at startup it marks unfinished test building as interrupted. A second process would mark the first one's work. To scale further, move that work to its own process first.
