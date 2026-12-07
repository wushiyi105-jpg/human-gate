# Human Gate

A human approval gate for high-risk customer communications.

Human Gate turns an agent's pending external action into an approval request, routes it by risk, records each human decision and seals a verifiable receipt when the gate closes.

## 0.3.1

- Bulk customer-email approvals with action, requester, audience size, template version, risk, context and evidence.
- Risk policy: one operator for low risk, one reviewer for medium, and security plus business-owner sign-off for high risk.
- Separation of duties: a requester cannot approve their own action; the same reviewer cannot sign twice; rejection needs a written reason.
- SHA-256 content digest over the request digest, policy, human decisions, closing time and boundaries. It supports comparison; it is not a signature and does not prove authenticated identity.
- Workbench, request register, create/detail pages, AI audit, BYOK settings, confirmation page and help.
- Four AI capabilities: judge, explain, generate an editable approval memo, and observe through bounded read-only tools. Each observe step needs its own confirmation.
- Local rules by default; optional BYOK with server-side AES-GCM storage, explicit preview/confirmation, no redirects and bounded responses.
- Versioned SQLite migration to schema 3, five-job CI, JUnit on Python 3.10/3.12, wheel and 16 browser evidence items.

## Run

```bash
uv sync --locked
uv run python -m app.cli demo
uv run python -m app.cli serve --port 8080
```

The local workbench is at `http://127.0.0.1:8080`.

## Boundaries

This is a local single-user approval desk, not an email sender. It does not provide multi-tenant permissions, production notifications, screen-reader testing or a full WCAG audit. Reviewer identity is self-reported rather than authenticated through enterprise SSO; separation checks compare strings only. A real model connection is left for the user to configure with their own key.

## References

- [HumanLayer](https://github.com/humanlayer/humanlayer), Apache-2.0: reference for deterministically gating risky tool calls behind human approval. This repository has its own request model, risk quorum, SQLite receipt and UI.
- [Temporal approval pattern](https://docs.temporal.io/design-patterns/approval): reference for multi-level approval, per-level decisions and stop-on-rejection. This repository uses SQLite transactions instead of a workflow engine.

No fork or upstream history was imported.

Author: 小米 · GitHub @wushiyi105-jpg · 17612850106
