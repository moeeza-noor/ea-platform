# Virtual Enterprise Architect — System Architecture

> "Your Enterprise Architecture Department, Powered by Agentic AI."

This document records the design decisions taken before implementation: system
architecture, data model, deployment boundaries and the phased implementation
plan. Section 9 tracks what is implemented today versus what is planned, so the
document never overstates the product.

## 1. Existing project inspection

The repository previously contained only *Rollback*, a Node.js bakery
storefront (`server.js`, `public/`, `test/`). It shares nothing with this
product, so it was left untouched and the EA platform now lives in its own
repository (this one), with its own backend, frontend, deployment and tests.

## 2. System architecture

```
 Channels                 Application tier                                   Data tier
 ─────────                ────────────────                                   ─────────
 Web (React SPA) ──► Nginx ──► FastAPI API ───────────────┬──► PostgreSQL (repository, RLS per tenant)
 Excel / PDF upload           │  auth · RBAC · tenancy     ├──► Object storage (documents, reports)
 REST API clients             │  repository service        ├──► Redis (rate limit, task queue)  [optional]
                              │  proposal / approval        └──► Vector index (pgvector)        [built]  
                              │  analysis · reports
                              │
                              └─► Agent runtime (in-process)
                                   Orchestrator
                                    ├─ Business · Application · Information
                                    ├─ Integration · Technology
                                    └─ Gap · Roadmap · Governance
                                   LLM provider abstraction
                                    ├─ Anthropic (SaaS)       ├─ OpenAI-compatible (Ollama, vLLM, LM Studio)
                                    └─ Deterministic engine (no model; always available, air-gap safe)
```

### 2.1 Principles that shaped the design

| Principle | Design consequence |
|---|---|
| Repository is the single source of truth | Agents never keep private state about the architecture. They read the repository and emit **change proposals**; only the repository service writes. |
| Conversation in, structure out | Each user message produces an `extraction` (stored on the message) and a `change_proposal` with typed operations. |
| Never silently turn assumptions into facts | Every entity/relationship carries `status` (proposed → pending_validation → verified / rejected / superseded), `confidence`, `source`, `source_ref`. Changes to verified records are *held* until a human approves them. |
| AS-IS and TO-BE never mix | `state` column on entities and relationships. TO-BE statements create TO-BE records; they never overwrite AS-IS. |
| Same product, two deployment models | One codebase; `DEPLOYMENT_PROFILE=saas|dedicated` switches billing, operator console, licensing and LLM provider defaults. |
| Isolation everywhere | Tenant id on every row, enforced in the service layer (`TenantScope`), in PostgreSQL row-level security, in retrieval (agent context built only from the tenant's rows) and in AI context (one tenant per prompt). |
| Evidence-based analysis | Every finding lists evidence entity ids, the rule that produced it, its classification (confirmed gap / potential gap / benchmark observation / missing information) and confidence. |

### 2.2 Agent runtime

The orchestrator handles one user turn as a pipeline. Each step emits an
activity event that the UI shows in the activity panel (streamed over SSE).

1. **Understand** – classify intent: `capture`, `change`, `aspiration`,
   `answer` (reply to a pending follow-up question), `query`, `analysis`,
   `explain`, `smalltalk`.
2. **Extract** – the configured LLM provider returns a JSON document that is
   validated against a strict schema. When no model is configured, or the
   model output is invalid, the deterministic engine (knowledge catalog +
   linguistic patterns) produces the same structure. Model output is never
   trusted as instructions; it is parsed as data.
3. **Route** – each extracted mention is routed to the specialist agent that
   owns its entity type (Application agent owns `application`, Technology
   agent owns `technology`/`infrastructure`/`database`/`cloud_service`, …).
4. **Enrich** – specialists consult the knowledge layer (product catalog,
   industry packs, frameworks) to classify the item, infer vendor/category,
   suggest capability mappings and lifecycle risks — all as *proposals* with
   reduced confidence.
5. **Resolve** – match mentions to existing records (normalised names,
   aliases, catalog identity) to avoid duplicates and to target updates.
6. **Propose** – build a change proposal (`create_entity`, `update_entity`,
   `create_relationship`, `change_lifecycle`, `supersede`). New records are
   written immediately as *proposed drafts*; changes to verified records wait
   for approval.
7. **Ask** – the follow-up planner ranks missing key attributes by
   architectural importance and context (industry, catalog variants, what was
   already asked) and asks at most two precise questions. The pending
   question is stored on the conversation so the next answer is applied to
   the right record and attribute.
8. **Respond** – compose the reply (LLM, or template in deterministic mode).

### 2.3 LLM provider abstraction

`app/agents/llm.py` defines `LLMProvider.complete_json()` and `.complete_text()`.
Implementations: `AnthropicProvider`, `OpenAICompatibleProvider` (Ollama,
vLLM, LM Studio, Azure-OpenAI-compatible gateways) and `NullProvider`
(deterministic engine only). The provider is selected per deployment (env) and
can be overridden per tenant. Agent logic is provider-agnostic.

## 3. Data model

All tables carry `tenant_id` except platform-level tables (marked *P*).

### 3.1 Platform, identity and commercial

| Table | Purpose |
|---|---|
| `tenants` | Organisation workspace: name, slug, industry, status, deployment profile, LLM override. |
| `users` (*P*) | Identity. `is_platform_admin`, `is_consultant` flags. Password hash (scrypt). |
| `memberships` | user ↔ tenant with role: `owner`, `admin`, `architect`, `contributor`, `viewer`. |
| `consultant_grants` | Explicit, expiring customer authorisation for an expert consultant to access a workspace. |
| `plans` (*P*) | Product catalog: price, included credits, limits, features. Seeded from configuration. |
| `subscriptions` | tenant ↔ plan, billing cycle, period, status, auto-renew. |
| `credit_ledger` | Append-only credit movements (grant, purchase, consumption, adjustment). Balance = sum. |
| `usage_events` | Metered AI usage per turn: agent, provider, tokens, credits. |
| `invoices` | Billing documents with status (draft/open/paid/void). |
| `partners` (*P*), `partner_users`, `partner_customers` | Reseller/consultancy ecosystem: referral, commission, pricing. Partners see commercial data only — never architecture data. |
| `licenses` (*P*) | Dedicated deployment licence (signed, offline-verifiable, expiry). |

### 3.2 Architecture repository

| Table | Purpose |
|---|---|
| `ea_entities` | Every architecture element. Columns: `entity_type`, `domain`, `name`, `normalized_name`, `description`, `state` (as_is/to_be), `status`, `lifecycle`, `attributes` (JSON, validated against the metamodel), `confidence`, `source` (conversation/import/manual/inference), `source_ref`, `owner`, `version`, audit fields. |
| `ea_entity_versions` | Full snapshot per version with change summary and actor → history and diffs. |
| `ea_relationships` | Typed, directed edges (`supports`, `integrates_with`, `flows_data_to`, `runs_on`, `hosted_on`, `part_of`, `replaces`, `addresses` …) with state, status, attributes, confidence. Graph queries run over this table. |
| `change_proposals` | A change set produced by an agent turn, import or analysis. `operations` JSON: each op has a kind, payload, target, `decision` (pending/approved/rejected/applied). |
| `conversations`, `messages` | Chat history; messages keep `extraction`, `activity`, `proposal_id`. Conversation `context` holds pending follow-up questions and discovery focus. |
| `documents` | Uploaded files (stored in object storage/disk, per-tenant prefix), parse status, extracted text. |
| `snapshots` | Point-in-time copies of the repository for AS-IS history and comparison. |
| `audit_log` | Every AI and human action: actor type (user/agent/system), action, object, before/after. |

The metamodel (`app/ea/metamodel.py`) defines entity types, their domain,
attributes, the *key attributes* used for completeness scoring and follow-up
questions, and allowed relationship types. It is code-configurable so that
new methodologies, industries and agents can extend it.

## 4. Deployment boundaries

### Model A — multi-tenant SaaS (`DEPLOYMENT_PROFILE=saas`)

* Shared application and database, logical tenant isolation (service layer +
  PostgreSQL RLS with `FORCE ROW LEVEL SECURITY`, tenant set per transaction).
* Operator console, billing, credits and partner module enabled.
* LLM: cloud provider (Anthropic) or a shared OpenAI-compatible endpoint. One
  tenant per prompt; no cross-tenant retrieval; no training on customer data.
* Files stored under `storage/<tenant_id>/`.

### Model B — dedicated deployment (`DEPLOYMENT_PROFILE=dedicated`)

* Entire stack (nginx, api, worker, postgres, redis, ollama) runs in the
  customer's VM/server via Docker Compose. Nothing calls the SaaS control
  plane. `OUTBOUND_NETWORK=deny` refuses any non-local LLM endpoint.
* Licence file verified offline (Ed25519 signature). On expiry the workspace
  becomes read-only, but **export, backup and reports always remain
  available** — customer data is never held hostage.
* Billing/partner/operator modules disabled; customer admins own users/roles.
* Model size is configurable: CPU-only VMs run small models (e.g. `qwen2.5:3b`,
  `llama3.2:3b`) or the deterministic engine; GPU hosts run larger models.
* Scripts: `install.sh`, `backup.sh`, `restore.sh`, `upgrade.sh`.

## 5. Security

* Auth: scrypt password hashing, short-lived JWT access tokens, tenant claim
  validated against live membership on every request. Tokens carry a per-user
  version: a password change, MFA change or "sign out everywhere" revokes all
  earlier tokens. Tokens are typed, so an MFA challenge or SSO hand-off token is
  never accepted as a session.
* MFA: TOTP (RFC 6238) with replay protection and single-use recovery codes
  (stored hashed); seeds encrypted with the master key. A workspace can require
  MFA; sessions without it then reach only account set-up (`app/core/totp.py`).
* SSO: OpenID Connect authorization code flow with PKCE, state and nonce; ID
  tokens verified against the provider's JWKS (issuer, audience, expiry). Email
  linking needs a provider-verified address; optional domain allow-list;
  one-time hand-off in the URL fragment (`app/core/oidc.py`, `app/api/sso.py`).
* Encryption: TLS at nginx (TLS 1.2/1.3, HSTS). Uploaded files are encrypted
  with AES-256-GCM under a per-workspace data key, itself wrapped by the master
  key (`DATA_ENCRYPTION_KEY`, rotatable). Database rows rely on volume/disk
  encryption (`app/core/crypto.py`).
* Deletion: closing a workspace starts a grace period (read + export only);
  the worker then deletes every tenant row and file, destroys the data key and
  keeps a deletion record (`app/services/lifecycle.py`).
* RBAC: permission matrix per role (`app/core/security.py`); every router declares
  required permission.
* Tenant isolation: `TenantScope` service helper + RLS + tests proving that a
  user of tenant A cannot read, update or search tenant B data.
* Prompt-injection: user content and documents are wrapped as quoted data,
  the model is asked only for JSON matching a schema, output is validated,
  and every resulting operation is checked against the metamodel and the
  user's permissions. Model output cannot approve, delete or cross tenants.
* Rate limiting per user/tenant, upload size/type limits, audit of every
  mutation, secrets only from environment.

## 6. API surface (prefix `/api`)

`auth` (register, login + MFA, me, MFA set-up, password, sign out everywhere, OIDC start/callback/exchange) · `entities` · `relationships` · `proposals`
(approve/reject per op or whole) · `conversations` (SSE turn streaming) ·
`imports` (Excel/CSV preview + commit, documents) · `dashboards` · `diagrams`
· `analysis` · `roadmap` · `reports` (xlsx, csv, pdf, pptx) · `audit` ·
`snapshots` · `admin` (users, roles, consultant grants) · `billing` · `platform`
(operator console) · `partners` · `license` · `health`.

## 7. Frontend

React + TypeScript + Vite + Tailwind. Navigation follows the product brief:
Executive Overview, Architecture Agent, Business / Application / Information /
Integration / Technology Architecture, Repository, Analysis, Gap Analysis,
Transformation Roadmap, Reports, Governance, Administration (+ Platform
console for operators). Diagrams use Cytoscape.js; charts use Recharts. Every
view is fed by the API — there are no static demo datasets.

## 8. Implementation plan

| Phase | Scope |
|---|---|
| 1 | Profiles, auth/RBAC, tenancy, repository + versioning + audit, metamodel, knowledge layer, orchestrator + specialist agents, conversational discovery with follow-ups, proposals & approvals, Excel/CSV import, dashboards, diagrams, exports. |
| 2 | AS-IS/TO-BE modelling, capability mapping vs industry packs, portfolio (TIME) analysis, rationalisation, completeness scoring, evidence-based recommendations, semantic retrieval (pgvector). |
| 3 | Roadmap engine, initiative prioritisation, governance standards & reviews, executive reporting, consultant collaboration. |
| 4 | Continuous intelligence, impact analysis, change management, deeper industry packs, workflow automation. |

## 9. Implementation status

See `README.md` → *Status* for the authoritative, current list of
implemented and pending capabilities.
