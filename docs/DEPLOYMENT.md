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

**1. Create the storage.** You need one PostgreSQL database with the `vector` extension and at least 400 MB free (the first copy took 226 MB), for example Neon, from the project's Storage tab. It also holds the search index.

If you use Neon's own tools (`neon init`, `neon env pull`, `neon checkout`): they write `DATABASE_URL` into the root `.env`, and this computer then uses the Neon database instead of its own. Move the direct address (`DATABASE_URL_UNPOOLED`) to `CLOUD_DATABASE_URL` and delete both `DATABASE_URL` lines before you start the site again. `neon.ts` and the root `package.json` belong to those tools; the app does not use them. `neon deploy` is not part of publishing this app.

**2. Copy the question bank to it.** In `.env` on your computer, set `CLOUD_DATABASE_URL`, then:

```bash
cd apps/api && uv run python -m app.cli publish
```

Save explanations first (`python -m app.cli explain`): `publish` copies them with the questions, but only into an empty database.

It copies the questions, search index, accounts and results, then stores every question picture. If it stops, run it again. Once the hosted database has content, `publish` never changes its accounts, results or questions: it only adds missing pictures. Run the model accuracy check before the first publish, because its result is copied too.

**3. Add the environment variables** in the Vercel project settings:

```env
DATABASE_URL=         # the Neon integration sets this itself; its pooled address is fine
JWT_SECRET=           # openssl rand -hex 32
ADMIN_PASSWORD=
WEB_ORIGIN=           # https://your-address, needed for your own domain
NEON_AUTH_BASE_URL=   # codes by email, forgotten passwords and Google
NEON_AUTH_JWKS_URL=
LLM_BASE_URL=
LLM_MODEL=
LLM_API_KEY=
LLM_MAX_CONCURRENCY=1
REDIS_URL=            # optional: without it each running copy counts wrong passwords separately
```

Both parts of the site read the Neon Auth settings and `JWT_SECRET`. Tell Neon your address, or Google cannot come back to it: `neon neon-auth domain add https://your-address`. `STUDENT_PASSWORD` is optional: it adds one student account that several people can share.

Do not set `API_URL`, `APP_ENV` or `VERCEL`. The API refuses to start with a missing database or a development password.

**4. Deploy**, then open `/api/health`. It should report `ok` for the database and the vector store. Set the function region to the one nearest the database, in the Vercel project settings under Functions: Singapore (`sin1`) for a Neon database in `ap-southeast-1`. A page makes up to 18 trips to the database, so a server on another continent adds seconds.

**Adding papers later.** Set `DATABASE_URL` to the hosted address for one command, `uv run python -m app.cli seed`, then run `publish` to add the new pictures. The same goes for database changes after an update: run `migrate` with the hosted `DATABASE_URL` before deploying.

**Size.** Vercel installs with `uv sync --no-dev`, which leaves out the `local` package group (PDF tools and the embedding model). That keeps the function near 180 MB. Above 225 MB, Vercel installs packages again at every cold start. Add anything heavy to the `local` group.

## With Docker Compose

You need Docker with Compose 2.24 or newer, about 6 GB of disk, and 2 GB of memory for the API.

1. Copy `.env.example` to `.env` and set `JWT_SECRET`, `POSTGRES_PASSWORD` and `ADMIN_PASSWORD`. Use `openssl rand -hex 32` for the first two. Compose refuses to start without them, and the API refuses the development passwords. For codes by email and Google, also set the two Neon Auth values.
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

- Give Neon Auth your own mail sender and Google keys. Neon lends both for testing only: its sender has a low limit, and its Google page shows Neon's name.
  - **Mail:** in the Neon Console, under Auth, enter your own SMTP server.
  - **Google:** create an OAuth client of type *Web application* at https://console.cloud.google.com, with the redirect address `NEON_AUTH_BASE_URL` + `/callback/google`. Then run `neon neon-auth oauth-provider update --provider-id google` with its ID and secret, and publish the consent screen.
  - **Addresses:** add yours with `neon neon-auth domain add`, then `neon neon-auth domain allow-localhost disable`.
- Create an account yourself both ways, and reset its password once.
- Publish a privacy policy. Student accounts hold names and email addresses, and many students are under 18.
- Get permission for the question papers. See [LIMITATIONS.md](LIMITATIONS.md).
- Choose a language model and run its accuracy check on the **AI model** admin page.
- Set up backups (below) and test restoring one.

## Without Docker

Provide PostgreSQL 14+ with pgvector 0.7 or newer, and optionally Redis. Set `DATABASE_URL` and `REDIS_URL`.

```bash
cd apps/api && uv sync --no-dev --group local && APP_ENV=production .venv/bin/python -m app.cli migrate
APP_ENV=production .venv/bin/uvicorn app.main:app --port 8000 --timeout-keep-alive 75

cd apps/web && npm ci && API_URL=http://127.0.0.1:8000 npm run build
mkdir -p .next/standalone/.next/static && cp -r .next/static/. .next/standalone/.next/static/
PORT=3000 node .next/standalone/server.js
```

`API_URL` is read when the web app is **built**, not when it starts. Scanned PDFs need Tesseract on the server.

## Running it

| Task | How |
|---|---|
| Health | `GET /api/health` returns 503 when PostgreSQL is down or the search index is missing |
| Update | `git pull && docker compose up -d --build`. Migrations run when the API starts |
| Backup | `docker compose exec postgres pg_dump -U neet -Fc neet > neet.dump`, plus the `data` volume (uploaded PDFs) and `Question Paper/` |
| Rebuild the search index | `docker compose exec api python -m app.cli reindex`. It is made from the questions and passages in the same database |
| New syllabus year | Admin, **Syllabus versions**: copy the current one, edit what changed, then make it active |
| Logs | `docker compose logs api`. One line per request with status, time and request ID |

## Visitor numbers

On Vercel, the site counts page visits with Vercel Web Analytics. Switch it on once in the Vercel project, under **Analytics**. Elsewhere the code leaves it out. Name it in your privacy policy.

## Many students at once

Set these in `.env`, then run `docker compose up -d`:

| Setting | What it does | Start with |
|---|---|---|
| `WEB_CONCURRENCY` | Server processes that share the work. Docker starts 2 | One for each processor core |
| `SIGNINS_PER_ADDRESS` | Sign-ins every 5 minutes from one internet address | 1500, enough for a school of 1,000 |
| `SIGNUPS_PER_ADDRESS` | New accounts an hour from one internet address | 1200. Lower it if someone creates accounts in bulk |

**Measured on 31 December 2026:** 1,000 simulated students doing the same thing at the same moment, with 3 server processes on a 4-core laptop that was also running the simulation, the database and other programs. No request failed, and all 1,000 results added up.

| Step | Half were served within | Everyone within |
|---|---|---|
| Create a full mock | 44 s | 61 s |
| Press start | 6 s | 9 s |
| Open the paper | 17 s | 32 s |
| Save an answer | 9 s | 12 s |
| Submit | 32 s | 62 s |

This went straight to the API. The web server in front of it, HTTPS, the internet and real hosting were not part of it, so measure again there. For an exam that starts at a fixed time, ask students to create the test a few minutes earlier. Signing in is slow on purpose, to protect passwords: about 16 a second on this laptop.

- With more than one process, set `REDIS_URL`, or each one counts sign-ins and wrong passwords on its own. Docker sets it.
- Wrong passwords have their own limits: in 5 minutes, 10 for one account and 200 for one address.
- One process at a time imports documents. If it stops, another takes over within about 15 seconds.
- The processes share 80 database connections. PostgreSQL allows 100 by default.
- A new test is chosen from a copy of the question bank up to 60 seconds old, and every chosen question is then checked in the database. A removed question never reaches a new test. A new one can take a minute to appear.
