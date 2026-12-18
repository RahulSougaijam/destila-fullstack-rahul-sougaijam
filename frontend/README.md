# PLANTHRU frontend

React + TypeScript + Vite + Tailwind. It is built and served by nginx in Docker, and nginx also passes `/api` to the API service. See the root [README](../README.md) for setup.

- Screens are in `src/pages/`, shared pieces in `src/components/`, and the API client and formatting in `src/lib/`.
- Type check and tests, without Node installed: `docker compose run --rm --build web-test` (from the repo root).
- With Node installed: `npm ci`, then `npm run dev` (expects the API on localhost:8000) and `npm test`.
