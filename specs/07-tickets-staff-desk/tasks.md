# Plan + Tasks: Feature 6 (Tickets & Staff Desk)

Plan:
1. `TicketDesk` is a small SQLite class: one `tickets` table with every T2 column, `created_at`/`updated_at` ISO timestamps, sequential `T-%04d` numbers from a counter row (so `:memory:` and file DBs both count correctly after reloads).
2. Dedupe (T7) queries open tickets for the customer with matching order_id (or matching reason when orderless); a hit appends an `add_note` line and returns `existing: True`.
3. Handover detection reuses Phase 1's whole-word whitespace-tolerant pattern style from `triage.py` for the T5 phrases plus R21 safety / R22 legal word lists, checked safety → legal → asked_for_human.
4. Approval/rejection are module functions taking `(desk, store, ...)` so no model is involved and customers have no path to them (T13).
5. CLI `staff` subcommands print tables/plain text and call the same functions; every mutation logs `ticket_created`/`ticket_updated`/`refund_paid`/`refund_ticket` (T12).

Tasks:
- [ ] `copilot/tickets.py`: REASONS, STATUSES, MOVES, detect_handover, TicketDesk, approve/reject
- [ ] ≥12 tests: T2 fields, T3 transitions (allow + refuse), T5 phrase matching, T7 dedupe+note, T8 ticket creation shape, T10 field whitelist, T11 ordering + approval recheck failure, persistence across reopen
- [ ] Staff CLI commands
- [ ] Full suite green offline
