# 04 — Super Admin Web Panel
Location: `apps/super-admin/` (Next.js 15, React 19, TypeScript, dark enterprise CSS).
- Files: `package.json`, `tsconfig.json`, `.env.example`, `src/app/layout.tsx`, `src/app/globals.css`, `src/app/page.tsx`.
- Connected to live Control Plane REST API (`NEXT_PUBLIC_CONTROL_PLANE_URL`). Zero hardcoded fake dashboard metrics.
- Supports MFA login, Overview metrics, Agents CRUD/toggle, RAG KB creation/hybrid search, Customers CRUD, Audit Logs, and navigation shells for Training, Manager, Skills/Tools, Workflows, Features, Models, and Releases.
- **Note:** `npm install` / `next build` was not executed in this turn to avoid installing large node_modules without user request.
