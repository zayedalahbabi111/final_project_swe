# UniBoard backend (Assignment 2)

FastAPI + SQLite implementation of the core REST API. Existing Assignment 1 PoC and documentation remain intact. SQLite is the current team-requested development database, superseding the earlier PostgreSQL proposal for this increment; the team should reconcile ADR-002 before submission. Local demo credentials substitute for university SSO, which is not implemented.

## Run from repository root

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
python -m backend.seed
uvicorn backend.main:app --reload
```

Swagger: http://127.0.0.1:8000/docs. Runtime specification: /openapi.json. Export: python -m backend.export_openapi. Set UNIBOARD_DB to a writable SQLite path; defaults to backend/uniboard.sqlite3. CORS_ORIGINS is a comma-separated list of permitted React origins (defaults to localhost/127.0.0.1 port 5173).

Demo only: login with university_id student, outsider, admin, admin2, moderator or reviewer; all use UniBoardDemo!2026. Do not deploy seeded demo identities or commit databases. Send Authorization: Bearer ACCESS_TOKEN on protected requests. Sessions expire after eight hours and logout revokes the session. Passwords are PBKDF2-SHA256 with random salts; only token hashes are stored. Production deployments additionally need SSO, TLS, login rate limits, operational backups and load testing.

## REST and authorization

- /auth/login, /auth/me, /auth/logout.
- /communities: authenticated discovery; club admins create; assigned community admins edit and manage membership. Users join/leave themselves. Last admin cannot leave or be removed.
- /posts: authenticated feed and details; community audience requires membership, draft visibility requires ownership (or assigned announcement admin); edit/delete drafts only. Published posts are immutable through author edit endpoints.
- /announcements: assigned community admins create drafts, edit using current version, and publish; members see published announcements. The announcements share the posts table with kind=announcement. Drafts increment version on edit.
- /posts/{id}/comments and /comments/{id}: visible published posts may be commented on unless disabled; only the author deletes their comment.
- /reports: report visible published content with defined reason.
- /moderation/reports: moderator-only queue and audited dismiss/remove. /moderation/outcomes: content-owner-only results. /moderation/reports/{id}/appeal: removal owner may appeal once. /moderation/appeals: moderator queue and independent reviewer uphold/restore; other outstanding removal decisions prevent restoration.

401 invalid credentials/session; 403 forbidden action; 404 missing/hidden resource; 409 invalid state/version; 422 validation. Content is sanitized using a strict HTML allowlist. React must render only sanitized HTML, and escape all other fields as text.

## Integration handoff

Aktore: use REST paths as documented; login returns access_token and user. Lists are JSON arrays; identifiers are integers. Fatima: use backend.db.database, backend.security.authenticate and backend.main.admin/clean_html (clean_html is imported into main). Announcements use posts.id, version and status; perform access/version check and mutation within one transaction, broadcast only after commit. Rowda: check assigned community admin for draft access; AI suggestions must not publish and must be sanitized before persistence. WebSocket and AI features are deliberately not implemented in this branch.

## Tests

```sh
python -m pytest backend/tests -q
```

Tests use a temporary SQLite database and fictional demo users. No claim of production performance, independent security audit, or real university identity integration. SQLite writes are serialized with BEGIN IMMEDIATE for a simple classroom implementation; measure concurrency before production use. AI-assisted implementation; the contributor should review and understand the code before merge.
