# Tasks: Tickets, Handover and Staff Desk

- Plan: specs/06-ticket-desk/plan.md

> Each task takes 30 minutes or less. Write tests before code. Tick [x] only when the check passes.

- [x] 1 (T1–T2): Add persistence, field, masking, and validation tests for `TicketDesk` | Files: tests/test_tickets.py, copilot/tickets.py | Done when: persisted ticket/refund survives reopen and invalid inputs are rejected
- [x] 2 (T3–T5): Add status-move, reason-priority, and handover-detection tests | Files: tests/test_tickets.py, copilot/tickets.py | Done when: all T3 moves and T4/T5 phrase checks pass
- [x] 3 (T6–T7): Add triage/fallback and duplicate-suppression tests | Files: tests/test_tickets.py, copilot/tickets.py, copilot/customer_agent.py | Done when: triage merges category/order/higher priority, failure still creates, and duplicates add note/return existing ticket
- [x] 4 (T8): Add small/large/ineligible refund and staff approve/reject tests | Files: tests/test_tickets.py, copilot/customer_agent.py, copilot/store.py, copilot/tickets.py | Done when: ≤ Rs 1,000 auto-pays, > Rs 1,000 creates triaged ticket, approval re-checks rules, rejection resolves
- [x] 5 (T9–T10): Add API handover suffix and customer ticket privacy tests | Files: tests/test_tickets.py, copilot/api.py, copilot/tickets.py | Done when: reply includes ticket suffix and only own five fields are exposed
- [x] 6 (T11–T13): Add open-list ordering, staff CLI/logs, and no-customer-approval tests | Files: tests/test_tickets.py, copilot/cli.py, copilot/tickets.py | Done when: urgent-first list, staff commands/log events, and customer tool restrictions pass
- [x] Last: run `.venv\Scripts\python.exe -m pytest -q tests/test_tickets.py` and `.venv\Scripts\python.exe -m pytest -q`, set spec status to Done | Done when: relevant tests green and unrelated failures documented
