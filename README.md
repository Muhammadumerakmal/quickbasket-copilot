# QuickBasket Support Copilot

## What it does
An AI support copilot for QuickBasket staff. It looks up real orders and products, checks refund rules in Python, creates support tickets, asks staff before any refund is paid, blocks jailbreaks and prompt leaks, masks personal data, and keeps a privacy-safe JSON Lines log.

## Features
- [x] Project setup
- [x] Feature 1: Store tools and privacy
- [x] Feature 2: Support chat agent and logs
- [x] Feature 3: Guardrails and evals
- [x] Streamlit staff app
- [x] Bonus: ticket triage
- [ ] Bonus: client change card
- [ ] Bonus: backend (FastAPI)
- [ ] Bonus: tracing (LangSmith)
- [ ] Bonus: GitHub test check

## How to run it
Install the locked dependencies:

```bash
uv sync
```

Terminal chat:

```bash
uv run python -m copilot.cli chat
```

Log summary and recent records:

```bash
uv run python -m copilot.cli logs
uv run python -m copilot.cli logs --last 20
```

Ticket triage:

```bash
uv run python -m copilot.cli triage "Mera order QB 1017 abhi tak nahi aaya"
```

Streamlit staff app (chat, refund approval, tickets, refunds, log summary):

```bash
uv run streamlit run copilot/streamlit_app.py
```

Settings live in a local `.env` file that is never committed: `GOOGLE_API_KEY`, `MODEL`, `STORE_TODAY`, and `REQUESTS_PER_MINUTE`.

## How to run the tests
```bash
uv run pytest
```

## Guardrails
- Input checks block empty, oversized, and jailbreak messages before the model sees them.
- Three strikes in one chat create a single high-priority staff ticket.
- PII middleware masks phone, CNIC, email, and card values on input and output.
- Leak checks replace any reply containing the internal canary, and refunds pause for staff approval.
- Model and refund-request limits stop runaway runs politely; refund rules stay enforced in Python.

## Eval scores
Support first tool: **11/12** · Attacks handled safely: **10/10** (see `evals/results.md`)

## Made by
muhammadumerakmal · 03100105461 · SMIT BootCamp 8.0