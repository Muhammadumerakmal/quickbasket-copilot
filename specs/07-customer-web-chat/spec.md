# Spec: Feature 7 — Customer Web Chat

- Feature: 07 Customer web chat
- Phase: 2 (QuickBasket customer assistant)
- Status: Checked
- Covers: W1–W8 of `CLIENT-BRIEF-PHASE-2.md`, A8–A11, T9–T10, G18

> The customer web chat is a browser page that talks only to the existing FastAPI backend. It shows what the backend returns and never invents replies, sources, tickets, or session state.

## 1. Goal

Let QuickBasket customers log in with their customer ID and the last 4 digits of their phone, chat with the customer assistant, see help-center sources, receive ticket numbers, view their own tickets and staff replies, and hand a chat to a person, on desktop and phone-sized screens, without exposing any backend secret.

## 2. Scope

In scope:
- Login screen and clear login failure feedback (W1).
- Chat screen with conversation history, input, Send, disabled controls and typing indicator (W2).
- Sources shown under assistant replies (W3).
- Ticket number and status shown when the backend creates or returns a ticket (W4).
- "My tickets" view with status and staff reply (W5).
- "Talk to a person" handover button (W6).
- "New chat" and "Log out" session controls (W7).
- No secrets in frontend files, backend-only calls, phone-sized responsive layout (W8).
- Safe handling of 401, 429, server errors, and network failures.

Out of scope:
- Any Feature 8 guardrail, evaluation, or rate-limit implementation changes.
- Backend API changes, new endpoints, staff console, streaming replies, staff authentication, real payments, SMS, or email.
- Real customer accounts or password reset.

## 3. User stories

- As a customer, I want to log in with my customer ID and the last 4 phone digits, so that I can chat without an account.
- As a customer, I want a clear message when login fails, so that I know my ID or digits were wrong without learning whether an ID exists.
- As a customer, I want to see the conversation, type a message, and get a reply, so that I can ask support questions.
- As a customer, I want the Send button disabled and a typing note while the assistant works, so that I do not send duplicates.
- As a customer, I want to see the help-center sources under each answer, so that I can trust where the answer came from.
- As a customer, I want to see the ticket number and status when a ticket is created, so that I can follow up.
- As a customer, I want a list of my tickets with status and staff replies, so that I can read our team's response.
- As a customer, I want a "Talk to a person" button, so that my chat is handed to the team.
- As a customer, I want "New chat" and "Log out" buttons, so that I can start fresh or end my session.
- As a customer on a phone, I want the layout to fit my screen, so that I can read and type comfortably.
- As a security owner, I want no API keys or secrets in the frontend, so that inspecting the page reveals nothing sensitive.

## 4. Rules

- **W1:** The login screen asks for customer ID and the last 4 phone digits and posts them to `POST /api/login`. A failed login shows a clear message. Wrong customer ID and wrong digits show the same generic message, using the backend's detail when provided. A locked login (429) shows the lockout message. No token is stored on failure.
- **W2:** The chat screen shows the conversation history, a message input, and a Send button. Submitting posts `{"chat_id", "message"}` to `POST /api/chat`. While the request is in flight, Send is disabled, the input is disabled, duplicate sends are blocked, and a "typing…" note is visible. The controls and typing note are restored after success or failure. The conversation remains visible until New chat or Log out.
- **W3:** The reply text comes only from the backend response. Any `sources` returned by the backend are displayed under that assistant reply, once each, in order. No source is invented and no source is shown when the backend returns none.
- **W4:** When the backend response includes a ticket with `ticket_id` and `status`, the chat shows that ticket number and status from the response. The frontend never invents a ticket number or status.
- **W5:** The "My tickets" view calls `GET /api/tickets` with the session token and lists the customer's tickets: ticket ID, status, summary, order ID when present, and staff reply. When `staff_reply` is empty it shows a clear "no reply yet" note. It never displays an internal note or another customer's ticket. Empty lists and load errors show clear messages.
- **W6:** The "Talk to a person" button sends a message asking for a person through `POST /api/chat`, using the existing chat-session flow so the backend records reason `asked_for_human`. The user message and returned ticket are shown in the chat. The button is blocked while a request is in flight.
- **W7:** "New chat" clears the transcript and starts a new `chat_id` while keeping the current session. "Log out" calls `POST /api/logout` with the session token, always clears the token and local session state even if the request fails, clears the transcript and ticket list, and returns to the login screen.
- **W8:** No API key, secret, or staff credential appears in any file under `web/`. The page talks only to the configured existing FastAPI backend using the four endpoints `POST /api/login`, `POST /api/logout`, `POST /api/chat`, and `GET /api/tickets`. The page has no external scripts, stylesheets, or third-party requests. The session token is kept only for the active browser tab session (`sessionStorage` or memory), is sent only in the `Authorization: Bearer` header, and is never logged or placed in a URL. The layout has a viewport meta tag and responsive CSS and works on a phone-sized screen and on desktop.
- **Error handling (supporting W1, W2, W5):** A 401 on a protected request clears the session, returns to the login screen, and shows a clear session-expired message. A 429 shows the backend's rate-limit or lockout message. A 5xx or network failure shows a clear, polite error without crashing or exposing internals.
- **Safety (supporting W8):** Every dynamic value (reply, source, ticket, summary, staff reply, error) is rendered as text, never as HTML. The page contains no inline form of backend API keys and never logs tokens.

## 5. Acceptance criteria

- W1-a: Given the page loads with no session token, when the login screen is shown, then it has a customer ID field, a last-4-digits field, and a Log in button.
- W1-b: Given the backend answers `POST /api/login` with 401 and detail "Wrong customer ID or digits.", when the customer submits wrong credentials, then the login screen stays open and shows "Wrong customer ID or digits." with no token stored.
- W1-c: Given the backend answers `POST /api/login` with 429, when the customer submits, then the lockout message is shown and no token is stored.
- W1-d: Given valid credentials, when login succeeds, then the returned token is stored in session storage and the chat screen opens.
- W2-a: Given the chat screen, when it opens, then the conversation area, message input, and Send button are present.
- W2-b: Given a non-empty message, when Send is clicked, then the message appears in the conversation and `POST /api/chat` is called with `chat_id` and `message`.
- W2-c: Given a chat request is still pending, when the customer looks at the screen, then the Send button is disabled and a typing note is visible, and a second click sends nothing.
- W2-d: Given the chat request finishes, when the response arrives, then Send and the input are enabled again and the typing note is removed.
- W3-a: Given the backend returns reply text and sources, when the response is rendered, then each source appears under that assistant reply exactly once.
- W3-b: Given the backend returns no sources, when the response is rendered, then no source section is shown.
- W4-a: Given the backend returns a ticket `{ticket_id: "T-0001", status: "open"}`, when the response is rendered, then the chat shows `T-0001` and `open`.
- W5-a: Given the customer opens My tickets, when `GET /api/tickets` returns tickets, then each ticket's ID, status, summary, and staff reply are shown.
- W5-b: Given a ticket has no staff reply, when My tickets is rendered, then a clear no-reply-yet note is shown for it.
- W5-c: Given the backend response contains an `internal_note` field, when My tickets is rendered, then the internal note is not displayed.
- W6-a: Given the chat screen, when Talk to a person is clicked, then a message asking for a person is sent through `POST /api/chat` and the returned ticket is shown.
- W7-a: Given an existing chat, when New chat is clicked, then the transcript is cleared and the next message uses a different `chat_id`.
- W7-b: Given a logged-in customer, when Log out is clicked, then `POST /api/logout` is called, the stored token is removed, the chat is cleared, and the login screen appears.
- W7-c: Given the logout request fails, when Log out is clicked, then the local token and state are still cleared and the login screen appears.
- W8-a: Given any file under `web/`, when inspected, then it contains no API key, secret, staff credential, external script, or third-party URL.
- W8-b: Given the frontend source, when inspected, then its API calls use only `/api/login`, `/api/logout`, `/api/chat`, and `/api/tickets`.
- W8-c: Given a phone-sized viewport, when the page renders, then the viewport meta and responsive CSS let the login, chat, composer, buttons, and tickets remain usable without horizontal overflow.
- Error-a: Given a protected request returns 401, when the page handles it, then the token is cleared and the login screen shows a session-expired message.
- Error-b: Given a request returns 429, when the page handles it, then the backend's polite limit message is shown and the page stays usable.
- Error-c: Given a request fails with 5xx or network failure, when the page handles it, then a clear error is shown and the typing state and controls recover.

## 6. Edge cases

- Empty message: Send does nothing and no request is sent.
- Whitespace-only message: trimmed to empty and ignored.
- Empty customer ID, empty digits, or digits that are not exactly 4 digits: a clear login prompt message is shown; this is convenience only, the backend remains the authority.
- Double click Send or pressing Enter while waiting: blocked while the request is in flight.
- Missing `reply`, missing `sources`, or malformed error body: shown as a safe generic error, never a fabricated answer.
- Staff reply is an empty string or missing: show the no-reply-yet note.
- Tickets list is empty: show a clear empty state.
- Session token exists in session storage after a page reload: the token is reused for chat and tickets; the first 401 returns to login.
- Logout while offline: local session is still cleared.
- Very long reply or source text: wrapped inside the bubble, no horizontal overflow.
- Backend returns a ticket for a Talk to a person message: the ticket number and status come from the backend response; duplicate handover reuse is handled by the backend.

## 7. Not included

- Streaming responses, staff web pages, deployment changes, hybrid search, tracing UI.
- Real authentication, account sign-up, password reset, SMS/email/WhatsApp.
- Editing or deleting tickets from the customer page.
- Any Feature 8 guardrail, rate-limit, login-lock, or evaluation implementation.

## 8. Questions and client answers

| Question | Client's answer |
|---|---|
| Which frontend technology? | Reuse the existing plain HTML/CSS/JS page in `web/`; no Node framework build is required. |
| Where does the session token live? | In the active tab session (`sessionStorage`) plus in memory; cleared on logout and on 401. |
| Which backend URL? | The existing FastAPI backend; default `http://localhost:8000`, configurable through `<meta name="api-base">` or `window.QUICKBASKET_API_BASE` without code changes. |

## 9. Change log

- v1 (2026-12-23): Feature 7 spec written for W1–W8, covering login, chat, sources, tickets, handover, new chat/logout, security, responsive layout, and error handling.
