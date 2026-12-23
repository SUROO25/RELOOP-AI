# ReLoop AI (core build, not yet run or tested)
## Setup
1. Install Docker Desktop.
2. Copy `.env.example` to `.env`. Fill in your LLM values from your provider's current docs, or leave blank for fallback mode.
3. Run `docker compose up`, then open http://localhost:8000 (API tester: /docs).
4. Reset the database: `docker compose down -v`.

## Demo
Register an owner and publish "Maths books", quantity 5. In another tab register a seeker, ask for "two maths books" at the same location, and Request.
The owner presses Refresh, accept, complete. The seeker presses Refresh, then Pass it forward.

## Added features
Pooled matching (several owners fill one need) and Pass-it-forward relay (relists with a link to the original).

## Not yet built
React/TypeScript, LangGraph, embeddings/pgvector search, document upload, organizations, admin, agent monitor page,
QR passport, messaging, payments, bundles, AI listing scanner, CSV dataset, tests, report.
The four agents are sequential logged steps in one orchestrator, not LangGraph agents.
