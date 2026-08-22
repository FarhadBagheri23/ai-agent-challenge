---
paths:
  - "frontend/src/**/*.{ts,tsx}"
---

# Frontend rules

Vite + React, not Next.js. There is no server runtime here: everything in this
directory ships to the browser and can be read by anyone.

## Boundaries

- Every call to an AI provider, vector store, or database goes through the FastAPI backend. No provider key ever reaches the browser — and in Vite, **anything named `VITE_*` is inlined into the bundle**, so a key in `.env` is a key on the internet.
- Call the backend with relative URLs (`/api/v1/...`). Vite proxies `/api` in dev, the reverse proxy does it in prod. No backend hostname in the bundle, no CORS preflight in dev.
- The UI renders permissions. It never decides them. Assume every hidden button can still be called with curl.

## Components

- Search shadcn/ui before writing a component: `pnpm dlx shadcn@latest add <name>`. The `shadcn` skill in `.agents/skills/` knows this project's config.
- Generated components in `src/components/ui/` are yours — edit them instead of wrapping them.
- Feature components in `src/components/`, one file per component, named exports.

## Data and state

- `useState` for UI state. Add TanStack Query only when a second server resource appears and caching actually hurts — one fetch does not need a cache layer.
- Stream agent responses with SSE and render progressively. Show which tool is running and what sources were cited, as soon as those exist.
- Every async surface has three explicit states: loading, empty, error. No silent failures.
- Abort in-flight requests with `AbortController` so a slow answer cannot overwrite a new one.

## Rendering model output

- Render LLM markdown with `react-markdown` and **never add `rehype-raw`**. Model output is untrusted input; that plugin is the XSS hole.
- Render citations as links back to the source document and section.

## Style

- Tailwind utility classes; extract a component rather than writing a long `className` twice.
- Semantic HTML, labelled form controls, visible focus states, keyboard reachable.
- No `any`. Shared types live in `frontend/src/types/` and mirror the backend response models — when a Pydantic model changes, the mirror changes in the same commit.

## Forms

- Validate on the client for UX only. The backend Pydantic model is the real check.
- Never trust a client-supplied `id`, `role`, `price`, or `tenant_id`.
