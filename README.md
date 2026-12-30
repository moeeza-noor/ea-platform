# Virtual Enterprise Architect

An AI-assisted, multi-agent enterprise architecture platform. People describe their organisation in plain
language; a team of architecture agents turns what they say into governed, versioned records in a central
repository. Dashboards, diagrams, gap analysis, roadmaps and reports are all computed from that repository.
None of them uses templates or demo data.

One codebase ships in two commercial models, selected by `DEPLOYMENT_PROFILE`:

| | **SaaS** (`saas`) | **Dedicated** (`dedicated`) |
|---|---|---|
| Tenancy | Many customer workspaces, isolated in the API and by PostgreSQL row-level security | Single organisation (more workspaces possible) |
| Sign-up | Self-service with trial credits | Closed; the administrator invites users |
| Commercial | Plans, credits, invoices, renewals, operator console, partner portal | Offline-verified signed licence; read-only on expiry, export always available |
| AI | Deterministic engine, or a cloud or self-hosted model | Deterministic engine or a **local** model (Ollama/vLLM). `OUTBOUND_NETWORK=deny` refuses any non-local endpoint |

The design is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). It covers the existing-project inspection, system architecture,
data model, deployment boundaries, security and the phased plan.

## Repository layout

```
.github/workflows/    CI: backend tests (SQLite + PostgreSQL), frontend build, Docker images, compose
backend/              FastAPI app (app/), tests (tests/)
  app/agents/         orchestrator, specialist agents, extraction, LLM providers
  app/ea/             metamodel and knowledge layer (product catalogue, industry packs, frameworks)
  app/services/       repository, analysis, diagrams, reports, importer, platform (billing/licensing)
  app/api/            REST + SSE endpoints
  app/worker.py       renewals (SaaS) / licence enforcement (dedicated)
  app/migrations/     Alembic schema migrations (applied automatically at start-up)
  app/retrieval/      embeddings, document chunking, tenant-scoped hybrid search
frontend/             React + TypeScript + Tailwind single-page app
deploy/               docker-compose, Dockerfiles, nginx, env examples, install/backup/restore/upgrade scripts
ops/license_tool.py   vendor-side licence key generation and signing
docs/ARCHITECTURE.md
```

## Run locally (development)

```bash
# backend (SQLite by default)
cd backend
pip install -r requirements-dev.txt
SECRET_KEY=dev-secret-change-me-0123456789abcdef \
BOOTSTRAP_ADMIN_EMAIL=operator@example.com BOOTSTRAP_ADMIN_PASSWORD='Operat0rPassw0rd' \
uvicorn app.main:app --reload --port 8000

# frontend (proxies /api to :8000)
cd frontend
npm install
npm run dev            # http://localhost:5173
```

`npm run build` writes `frontend/dist`. When that folder exists, the backend serves it itself at
http://localhost:8000.

Tests:

```bash
cd backend
python -m pytest tests                                                     # SQLite
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/ea_test python -m pytest tests   # PostgreSQL, incl. RLS test
```

The PostgreSQL user for tests must **not** be a superuser, because superusers bypass row-level security.
CI runs both suites on every pull request (`.github/workflows/ci.yml`), together with the frontend typecheck and
build, both Docker image builds and a validation of the compose files for both profiles.

### Database schema changes

The schema is managed with Alembic (`backend/app/migrations`). The API and the worker apply pending migrations
at start-up, one process at a time (PostgreSQL advisory lock), so an upgrade is: back up, deploy the new images,
restart. A database created before migrations existed is adopted automatically.

When you change a model in `app/core/models.py`, add a migration in the same change:

```bash
cd backend
DATABASE_URL=sqlite:///./data/dev.sqlite alembic upgrade head          # bring a scratch DB to the current head
DATABASE_URL=sqlite:///./data/dev.sqlite alembic revision --autogenerate -m "add owner to interfaces"
# review the generated file in app/migrations/versions, then run the tests
```

`tests/test_migrations.py` fails when the models and the migrated schema differ, when a downgrade/upgrade round
trip breaks, or (on PostgreSQL) when a table with a `tenant_id` column lacks forced row-level security. A new
tenant table therefore needs its RLS policy in its migration; copy the pattern from `0001_baseline.py`.

## Deploy with Docker Compose (Ubuntu)

```bash
cd deploy
./scripts/install.sh saas        # or: dedicated   — first run creates .env with generated secrets
$EDITOR .env                     # set BOOTSTRAP_ADMIN_* (and licence values for dedicated)
./scripts/install.sh saas        # builds and starts postgres, redis, backend, worker, web
```

* The web container (nginx) is the only published service. **TLS:** put the certificate chain and key in
  `deploy/certs/tls.crt` and `deploy/certs/tls.key`. Then nginx serves HTTPS on `HTTPS_PORT` (default 8443) with
  TLS 1.2/1.3 and HSTS, and redirects `HTTP_PORT` to it. With `TLS_MODE=on` (the dedicated default),
  `install.sh` creates a self-signed certificate for `TLS_HOSTNAME` if none exists, and nginx refuses to start
  without one. `TLS_MODE=off` serves plain HTTP for use behind a load balancer that terminates TLS. Set
  `PUBLIC_URL` to the address users open.
* **Encryption at rest:** `install.sh` generates `DATA_ENCRYPTION_KEY` (`scripts/ensure-keys.sh` adds it when
  upgrading). Uploaded documents are encrypted with a per-workspace key wrapped by it, and MFA seeds with it
  directly. **Keep a copy of the key outside the backups:** a backup restored without it has unreadable documents
  and MFA set-ups. To rotate it, move the current value to `DATA_ENCRYPTION_OLD_KEYS`, set a new one and
  restart. Workspace keys are re-wrapped as they are used, and the old key can be removed afterwards. The
  database itself (records, conversations, the extracted text used for search) is not encrypted by the
  application. Run PostgreSQL and the `storage` volume on encrypted disks (LUKS or your cloud provider's
  volume encryption).
* **Single sign-on (OIDC):** register the redirect URI `<PUBLIC_URL>/api/auth/oidc/callback` with your identity
  provider (Entra ID, Okta, Google Workspace, Keycloak, ADFS…). Then set `OIDC_ISSUER`, `OIDC_CLIENT_ID` and
  `OIDC_CLIENT_SECRET`; the sign-in page shows the SSO button.
  * Existing accounts are linked by provider-verified email.
  * `OIDC_ALLOWED_DOMAINS` restricts who can sign in.
  * With `OIDC_AUTO_PROVISION=true` (the dedicated default), new users join the organisation's workspace with
    `OIDC_DEFAULT_ROLE`.
  * In air-gapped mode the provider must be on the internal network.
* **MFA:** each user can turn on two-step verification (authenticator app, offline) under *Administration → My
  account & security*. An owner who uses it can then require it for the whole workspace.
* **Closing a workspace** (owner, *Administration → Workspace*) makes it read-only for `DELETION_GRACE_DAYS`
  (default 30), during which it can still be exported or reopened. The worker then deletes all of its rows and
  files, destroys its encryption key and records the deletion. Database backups taken earlier still contain the
  data until they leave your backup rotation; set that retention to match your deletion commitments.
* The application connects to PostgreSQL as a non-superuser role (`APP_DB_USER`), which
  `postgres-init/01-app-role.sh` creates. Row-level security therefore applies to every query.
* The dedicated profile with a local model: set `LLM_PROVIDER=openai_compatible`,
  `LLM_BASE_URL=http://ollama:11434/v1` and `LLM_MODEL`. `install.sh` then also starts the `ollama` service
  (compose profile `local-llm`) and pulls the model.
* **Air-gapped installation:** on a connected machine, run `docker compose build`, then `docker save` the
  images plus `pgvector/pgvector:pg16`, `redis:7-alpine` and `ollama/ollama`. Copy the model directory from an
  Ollama volume as well. On the target, `docker load` the images and restore the model into the `ollama`
  volume. Run `./scripts/upgrade.sh --offline` for later upgrades. Block egress at the host firewall too.
* **Networks with TLS inspection:** copy `docker-compose.ca.yml.example` to `docker-compose.ca.yml`, point it at
  your CA bundle, and build with `-f docker-compose.yml -f docker-compose.ca.yml`. The CA is passed as a build
  secret and is not stored in the images.
* Backups: `./scripts/backup.sh` (database dump + documents + checksums) and
  `./scripts/restore.sh backups/<timestamp>`.
* **Semantic search** works out of the box with the built-in embedder (`EMBEDDING_PROVIDER=hashing`): offline,
  no model, no GPU. For search that understands paraphrases, serve an embedding model locally and set
  `EMBEDDING_PROVIDER=openai_compatible`, `EMBEDDING_BASE_URL=http://ollama:11434/v1`,
  `EMBEDDING_MODEL=nomic-embed-text` (`install.sh` pulls it into the bundled Ollama). Changing the model
  re-indexes automatically. Under `OUTBOUND_NETWORK=deny` only local or private endpoints are accepted.
* **Upgrading an install created before semantic search** (database image `postgres:16-alpine`): the database
  image is now `pgvector/pgvector:pg16`. Do not reuse the old data volume with the new image, because Alpine
  and Debian sort text differently and indexes could become inconsistent. Back up with `./scripts/backup.sh`,
  pull the new release, remove the old `pgdata` volume, start the stack (the init script creates the role and
  the `vector` extension), then `./scripts/restore.sh backups/<timestamp>`.

### Licences (dedicated)

```bash
python ops/license_tool.py keygen --out vendor_key            # vendor, once; keep vendor_key.private secret
python ops/license_tool.py sign --key vendor_key.private --customer "Acme Bank" \
       --expires 2027-12-31 --max-users 250 --out license.json
```

The customer sets `LICENSE_PUBLIC_KEY` to the contents of `vendor_key.public`. They then either place
`license.json` in `deploy/license/` or paste it in *Administration → Licence*. Verification works offline.
When a licence expires, workspaces become read-only, but reports and full data export keep working.

## Using the platform

1. **Architecture Agent:** describe your landscape, for example *"We are a retail bank. We use SAP for
   finance, Salesforce for CRM and Temenos as our core banking system, running on Oracle Database 11g."*
   * The agents classify each item and enrich it from the knowledge base (vendor, category, lifecycle,
     end-of-support dates).
   * They infer capabilities with reduced confidence and record every fact as a **proposed** record that
     carries its source, evidence and confidence.
   * They then ask context-aware follow-up questions, such as which SAP product, which deployment model, or
     the protocol and frequency of an integration. Quick-reply chips answer them in one click.
   * Natural-language changes work too: *"We are migrating from Siebel to Salesforce"* supersedes the old
     record and keeps its history and relationships.
2. **Import:** Excel/CSV inventories are mapped column by column and matched against existing records to
   avoid duplicates. Documents (PDF/DOCX/PPTX/TXT/MD) are treated as untrusted input. Facts extracted from
   them become low-confidence proposals.
3. **Governance:** new records are applied immediately as unverified drafts. Changes to verified records,
   lifecycle changes and supersessions wait for approval. You approve or reject each operation or a whole
   proposal. Every action is in the audit log, and baselines can be captured and compared.
4. **Domain views:**
   * Business: capability map with coverage and the industry reference model.
   * Application, Information, Integration and Technology: charts, inventories and interactive diagrams
     with AS-IS/TO-BE, unverified items dashed, click-through to the profile and PNG export.
5. **Analysis and Gap Analysis:** each finding is labelled *confirmed gap*, *potential gap*,
   *AI recommendation*, *benchmark observation* or *missing information*. Each one cites the records it is
   based on. Findings can be validated or dismissed, and turned into a draft roadmap.
6. **Roadmap:** initiatives in phases, linked to objectives and gaps, each approved or rejected by a person.
7. **Reports:** 14 report types in PDF, Excel, PowerPoint and CSV, generated from the live repository.
   Unverified content is labelled.
8. **Search and grounded answers:** *Architecture Repository → Ask the repository and documents* searches
   uploaded documents and repository records by meaning. The agent answers questions such as *"What does our
   DR policy say about payments?"* from the same index and cites the document and passage. With a model
   configured it summarises the retrieved passages only; without one it quotes them. Retrieved text is treated
   as untrusted content: it is fenced off in prompts and never acted upon.

## Status

What is implemented and verified (backend test suite on SQLite and PostgreSQL, plus browser-driven
end-to-end runs of the built UI and of the Docker Compose stack in both profiles):

* Deployment profiles and feature boundaries (SaaS vs dedicated), with an outbound-network policy that refuses
  cloud or non-local AI endpoints in dedicated mode.
* Authentication and access:
  * scrypt passwords and JWT sessions that can be revoked (password change, MFA change, sign out everywhere);
  * a role/permission matrix enforced on every endpoint;
  * TOTP two-step verification with recovery codes and an optional per-workspace requirement;
  * OpenID Connect single sign-on (PKCE, state, nonce, JWKS-verified ID tokens), tested against a simulated
    provider.
* Encryption: HTTPS at nginx (TLS 1.2/1.3, HSTS, self-signed bootstrap); uploaded files encrypted with
  AES-256-GCM under per-workspace keys wrapped by a rotatable master key.
* Workspace closure with a grace period, then verified deletion of every row and file, destruction of the
  workspace key, and a deletion record.
* Tenant isolation, in two layers:
  * every query is scoped to a tenant;
  * PostgreSQL forces row-level security on tenant tables. A test confirms the DB blocks cross-tenant
    reads, updates and deletes even without application filters.
* Consultant access only through an explicit, expiring and revocable customer grant. The partner portal
  shows commercial data only.
* Metamodel-driven repository:
  * 25 entity types and 19 relationship types;
  * every change creates a version, and every action is audited;
  * duplicate detection, search, bulk verification, snapshots and comparison.
* Multi-agent discovery:
  * an orchestrator plus business, application, information, integration, technology, gap, roadmap and
    governance agents;
  * a deterministic extraction engine that works with no model, optionally strengthened by an LLM whose
    output is schema-validated;
  * follow-up questions, change handling (migrate, replace, upgrade, retire, introduce, move) and
    proposals with human approval;
  * streaming responses (SSE).
* Knowledge layer:
  * about 130 enterprise products with editions and vendor end-of-support dates;
  * 8 industry packs with capability reference models, regulations and discovery questions;
  * TOGAF, ArchiMate, Gartner TIME, IT4IT and COBIT reference concepts.
* Semantic retrieval:
  * pgvector on PostgreSQL (exact search per workspace), with a built-in offline embedder or any
    OpenAI-compatible embedding server (Ollama, vLLM, TEI);
  * hybrid ranking (vector similarity re-ranked by word overlap), over document passages and repository
    records, kept in sync on upload, on search and by the worker;
  * each workspace's passages are filtered by tenant and behind forced row-level security; tests check that one
    workspace never retrieves another's content.
* Analysis rules, TIME suggestions, completeness scoring, capability coverage, the roadmap generator, and
  14 report types in 4 formats.
* SaaS commerce:
  * plans, a credit ledger, usage metering, invoices and renewals (the worker runs them; expired workspaces
    become read-only);
  * an operator console and partner referral/resale.
* Dedicated: Ed25519 offline licences, read-only on expiry, full ZIP export, and backup/restore/upgrade
  scripts.

Known limitations / next steps:

* **Payments:** invoices are recorded and marked paid by an operator; there is no payment-gateway integration
  yet (Stripe or similar would be wired to `mark_invoice_paid`).
* **Semantic retrieval limits:** the built-in embedder matches shared vocabulary and word forms, not
  paraphrases; use a real embedding model for that. Re-ranking is lexical, not a cross-encoder model. Search is
  exact (no ANN index), which is fast for thousands of passages per workspace; add an HNSW index per embedding
  dimension before indexing millions. Conversation history is not indexed.
* **Redis** is provisioned but not yet used (rate limiting is in-process, which is correct for a single backend
  replica; move it to Redis before scaling out).
* **Document ingestion** captures entities and relationships. Change statements found in documents, such as
  "we plan to replace X", are not yet turned into change proposals. Only conversation turns do that today.
* **Identity:** SAML is not supported; use the identity provider's OIDC endpoint. SCIM provisioning and
  email delivery for invitations are not implemented (temporary passwords are shown to the inviting admin).
  SSO is tested against a simulated provider, not yet against a specific vendor's tenant.
* **Encryption at rest** covers uploaded files and MFA seeds. Database contents rely on disk/volume
  encryption. The master key lives in `.env`; there is no HSM/KMS integration yet.
* **Internal traffic** between containers (backend ↔ PostgreSQL/Redis/Ollama) runs unencrypted on the private
  Docker network.
* **Frontend dependency:** `npm audit` reports advisories for react-router 6 (open redirect via crafted links,
  ReDoS in route matching). The fix requires react-router 7, which is a breaking upgrade and is still to do.
* The LLM path is tested against the provider interfaces; quality with a specific local model should be evaluated
  on customer-like data before go-live.
