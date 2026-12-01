# Domain Evidence interface

The React interface of the deployed domain evidence service. Design, rules and decisions:
[`docs/design/2026-12-01-react-interface.md`](../docs/design/2026-12-01-react-interface.md).

- **Look:** TACC Core-Styles (`@tacc/core-styles`), imported layer by layer in `src/styles/globals.css` (the bundles pull
  Roboto from Google Fonts, which the service's Content Security Policy forbids). Tailwind for layout only; Radix for
  behaviour (accordion, collapsible, tooltip, toast). Never `dangerouslySetInnerHTML`, pop-up selects or modal dialogs:
  the test setup fails on any injected `<style>`.
- **Data:** `src/lib/api.ts` names every service route (a Python test checks); `src/lib/queries/` holds the TanStack
  Query hooks; `src/lib/errors.ts` explains each error code.
- **Routes:** `src/router.tsx`, all under `/app`; the Tapis callback is handled in `src/lib/auth/callback.ts` before
  React mounts.

```bash
npm ci
npm run dev        # http://127.0.0.1:5175/app/?as=<you>, proxying API paths to the service on 8093 (DSS_API_URL to change)
npm test           # Vitest + Testing Library + MSW + axe
npm run lint && npm run typecheck
npm run build      # -> ../src/scientific_dss_kag/static/app (git-ignored; packaged by hatch and the image)
```

Without a database or models: `uv run python ../scripts/demo_service.py` serves the built interface on port 8099 with
seeded data (`?as=alice`, `rita` or `max`).
