# Spec: Feature 7 — Customer Web Chat (Next.js)

- Feature: 08 Web Chat
- Status: Planned

> Covers W1–W8 and X1 (separate from the Phase 1 staff console).

## 1. Goal
A Next.js page on `FRONTEND_ORIGIN` (http://localhost:3000) where customers log in, chat with the assistant, see sources and tickets, and manage their session. It talks only to our FastAPI backend.

## 2. Rules
- W1: login screen (customer ID + last 4 digits) with the backend's error message on failure.
- W2: chat screen with conversation, message box, Send; Send disabled while waiting; "typing…" note.
- W3: sources shown under each assistant answer.
- W4: ticket number + status shown in the chat when one is created.
- W5: "My tickets" view listing number, status, staff reply.
- W6: "Talk to a person" button sends a handover request (reason `asked_for_human`).
- W7: "New chat" (fresh chat_id) and "Log out" (backend logout + forget token).
- W8: no API keys or secrets in the page; only backend calls; works phone-sized. Token kept in memory/sessionStorage of the page only, never logged.
- A10: backend CORS allows exactly `FRONTEND_ORIGIN`; the Next.js dev server origin must match it.

## 3. Plan + tasks
- [ ] `web/` Next.js app (app router, plain fetch, no extra deps beyond next/react)
- [ ] Login page + token storage + 401 handling
- [ ] Chat page: messages, sources, ticket banner, typing state, disabled Send
- [ ] My tickets view; Talk to a person; New chat; Log out
- [ ] Mobile-friendly CSS; `grep` proof of no secrets in `web/`
