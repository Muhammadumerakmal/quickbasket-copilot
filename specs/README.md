# specs folder

Each feature gets its own folder with 3 files:

```
specs/
  01-store-tools/
    spec.md    WHAT we build and WHY (rules, acceptance criteria)
    plan.md    HOW we build it (files, functions, LangChain parts, tests)
    tasks.md   Small steps in order, each with a check
  02-agent-logs/
  03-guardrails/
```

- `_templates/` has empty files to copy.
- `_example-library-loans/` shows filled files for a different app. Use it to see the level of detail. Do not copy it.

Current feature folders:

- `setup/` — project setup (S1–S7)
- `01-store-tools/` — Feature 1 (R1–R18)
- `02-chat-agent-logs/` — Feature 2 (R24–R29, L1–L8)
- `03-guardrails/` — Feature 3 (G1–G12)
- `04-triage/` — Bonus 1 ticket triage (R19–R23); path matches the assignment
- `05-streamlit/` — original Streamlit staff app
- `06-production-ui/` — production console, persistence, auth, and security
- `07-backend-api/` — FastAPI backend bonus
- `08-tracing/` — optional LangSmith tracing bonus
- `09-ci/` — GitHub Actions test workflow bonus
- `10-change-card/` — client change card bonus (blocked until the card is supplied)
