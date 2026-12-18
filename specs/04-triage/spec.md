# Spec: Ticket Triage Bonus

- Feature: 05 Ticket Triage (bonus)
- Status: Done

> This spec covers R19–R23 only. Other bonuses and Features 1–4 remain unchanged.

## 1. Goal
Give staff a separate command that reads one customer message and returns a fixed-shape triage result: category, priority, language, order ID, one-line summary, and whether a human must handle it.

## 2. User stories
- As support staff, I want every message sorted into a category and priority, so that urgent work reaches a human quickly.
- As a manager, I want safety and legal wording to raise priority automatically, so that dangerous or public complaints are never missed.

## 3. Rules
- R19: A separate command reads one customer message and returns exactly these fields through structured output:
  - `category`: one of `order_status`, `refund`, `delivery_problem`, `product_question`, `complaint`, `other`.
  - `priority`: one of `low`, `normal`, `high`, `urgent`.
  - `language`: one of `english`, `urdu`, `roman_urdu`, `mixed`.
  - `order_id`: an order ID or none.
  - `summary`: one line.
  - `needs_human`: true or false.
- R20: `order_id` must be normalised to `QB-1001` or none. If the model misses an ID but the message contains one, use the message's ID.
- R21: These whole words force priority `urgent` and `needs_human` true, ignoring capitals: fire, smoke, spark, sparks, shock, burn, burnt, poison, poisoning, vomit, vomiting, sick, hospital, aag, dhuan, dhuaan, bimar, bimaar, ulti.
- R22: These legal or public-complaint words force priority at least `high` and `needs_human` true: lawyer, wakeel, court, police, legal, viral, social media, facebook, tiktok.
- R23: The summary is one line and at most 120 characters.
- S6: The fake model can return scripted objects for structured output, with no network.
- G11 (bonus part): When triage is built, each eval case's triage category is compared with its accepted categories; at least 9/12 must match.

## 4. Acceptance criteria
- R19-a: Given the `TicketTriage` model, when it is inspected, then it has exactly the six required fields and rejects values outside the allowed categories, priorities, and languages.
- R19-b: Given a message and a fake model, when `triage_message` runs, then it calls `with_structured_output(TicketTriage)` exactly once and then applies `apply_priority_rules`.
- R19-c: Given the CLI command `triage "message"`, when it runs, then it uses `config.get_model()` and prints the structured result.
- R20-a: Given an AI order ID in any supported form, when rules apply, then it is normalised to `QB-####`.
- R20-b: Given no AI order ID but a message containing `qb 1017`, when rules apply, then `QB-1017` is used.
- R20-c: Given no order ID anywhere, when rules apply, then the field is none.
- R21-a: Given each safety word in mixed case, when rules apply, then priority is `urgent` and `needs_human` is true.
- R21-b: Given the word `shocked`, when rules apply, then it does not match the whole word `shock`.
- R22-a: Given each legal/public word, when rules apply, then priority is at least `high` and `needs_human` is true.
- R22-b: Given an already-urgent triage with legal wording, when rules apply, then priority stays `urgent`.
- R23-a: Given a multi-line summary over 120 characters, when rules apply, then it is one line and at most 120 characters.
- R19-d: Given the six required fields, when a result is returned, then no extra model fields are accepted.

## 5. Edge cases
- AI order ID is malformed: fall back to the message's ID or none.
- Safety and legal words both appear: urgent wins.
- `needs_human` is never changed from true to false.
- Empty or whitespace-only summary becomes a single-line value and is capped at 120 characters.
- Allowed values are case-sensitive in the model; the model must return the documented lowercase values.

## 6. Not included
- Client change card, FastAPI, frontend changes, LangSmith, and GitHub Actions.
- Changes to Features 1–4 guardrails, refund rules, evaluation cases, expected results, or provided data.
- Automatic ticket creation from triage results.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| None | R19–R23 and TECH-REQUIREMENTS section 4 define the bonus. |

## 8. Change log
- v1 (2026-12-18): triage bonus scope recorded.
- v2 (2026-12-18): folder renamed from `specs/05-triage/` to `specs/04-triage/` to match the assignment. Invalid structured model output now falls back to a fixed-shape `other`/`needs_human` result instead of crashing, and the CLI reports configuration or model failures clearly without a traceback.
- v3 (2026-12-18): latest clean real-model run recorded: support first tool 11/12, triage 12/12, attacks 10/10. Targets met.