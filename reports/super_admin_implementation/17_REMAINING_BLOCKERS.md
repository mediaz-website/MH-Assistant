# 17 — Remaining Blockers
1. **Live Supabase Deployment:** No live project URL/credentials configured — SQL migrations (`0001`/`0002`) are ready but not yet executed on a live Postgres instance.
2. **Live Cloudflare Worker Deployment:** Hardened `worker.js` is tested locally in Node.js but NOT deployed to `relay.mediazhub.com`. Must deploy together with Windows/Android client cutover to `/ws/{tenant_id}/{peer_id}`.
3. **Production Ed25519 Signing Key:** Must be generated offline and stored in CI/CD secret vault.
4. **Next.js `npm install` / `next build`:** Web app source is complete; build verification awaits `npm install`.
5. **Combined Pytest+Qt Windows Exit Code:** Standalone security/backend suite exits `0`, while the combined Qt offscreen run still reports `-1073740791` during Windows interpreter teardown.
