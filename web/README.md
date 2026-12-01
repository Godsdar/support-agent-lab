# Support Agent Lab - web

TypeScript front end (Vite + React 19) and a Node.js backend-for-frontend (Fastify 5)
for the Quokka support RAG demo. The FastAPI backend lives in `../backend`.

## Scripts

| Script | What it does |
|---|---|
| `npm run dev` | Vite on :5173 (proxies `/api` and `/bff` to :3000) and the BFF via `tsx watch` |
| `npm run dev:web` / `npm run dev:bff` | Either half on its own |
| `npm run build` | Vite build to `dist/client`, `tsc` of the BFF to `dist/server` |
| `npm start` | `node dist/server/index.js` (serves the SPA and the BFF on one port) |
| `npm run typecheck` | `tsc --noEmit` for the SPA (plus tests) and the server |
| `npm test` | vitest (SSE parser, chat reducer, markdown, BFF against a stub backend) |

Docker: `docker build -t support-agent-lab-web . && docker run -p 3000:3000 -e BACKEND_URL=http://host.docker.internal:8000 support-agent-lab-web`

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `3000` | BFF listen port |
| `BACKEND_URL` | `http://localhost:8000` | FastAPI base URL |
| `COOKIE_SECURE` | unset | `true` marks the session cookie `Secure`; set it whenever the site is served over HTTPS |

## BFF architecture

```
browser  --cookie qc_session (httpOnly)-->  Fastify BFF  --Authorization: Bearer-->  FastAPI
```

- `POST /bff/login` exchanges email and password for the backend's JWT and stores it in an
  `httpOnly`, `SameSite=Strict` cookie. The response body is only the user (`email`, `role`).
- `/api/*` is a streaming reverse proxy: the cookie is turned into a bearer header, the
  upstream body (including SSE) is piped back without buffering, and the upstream request is
  aborted if the browser disconnects.
- Unsafe requests to `/api/*` and `/bff/logout` need the header `x-qc-csrf: 1` (the SPA always
  sends it; a cross-site form cannot).
- Every response carries `nosniff`, `referrer-policy: same-origin` and a self-only CSP.
- The built SPA is served from `dist/client` with a fallback to `index.html`.
- `buildServer(opts)` in `server/app.ts` is separate from the `listen` entrypoint in
  `server/index.ts` so tests can start it against a stub backend.

### Why the token stays server-side

A JWT in `localStorage` or readable JS is exfiltrated by any XSS. With an `httpOnly` cookie the
page's scripts never see the token, so an injected script can at most make requests while the
page is open, not steal a credential that works elsewhere. `SameSite=Strict` plus the CSRF
header cover the cookie's ambient-authority downside, and keeping the backend URL and its
auth scheme behind the BFF means the browser talks to a single origin (no CORS).
