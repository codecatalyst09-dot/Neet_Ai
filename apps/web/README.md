# Web app

Next.js App Router, TypeScript and Tailwind. All data comes from the API through `/api/*` on the same origin (see `rewrites` in `next.config.ts`), so the browser never holds an API key or calls another server.

| Folder | What is in it |
|---|---|
| `app/(app)` | Signed-in pages, including `admin/` |
| `app/exam` | The exam screen, outside the normal layout |
| `components` | Shared parts. `ui/` has the basic controls, `art.tsx` the 3D pictures, `landing/` the front page |
| `public/art`, `app/fonts` | Rendered graphics and the three fonts. See [design/README.md](../../design/README.md) |
| `lib/answer-queue.ts` | Saves answers, and keeps them on the device while offline |
| `tests` | Vitest component tests |
| `e2e` | Playwright tests against a running server |

```bash
npm run dev                                  # needs the API on port 8000
npm run typecheck && npm run lint && npm test
npm run e2e                                  # needs both servers and Google Chrome; creates tests in the student account
```

Request and response types live in `packages/shared-types`.
