# Plan: Feature 7 — Customer Web Chat

- Spec: specs/07-customer-web-chat/spec.md

> The plan describes HOW. It adds no new rules beyond the spec.

## 1. Approach

Keep the existing plain HTML/CSS/JS frontend in `web/` (no framework, no build toolchain required). Rewrite `web/index.html` with three screens (login, chat, tickets), a small state object, a single `apiRequest` helper for the four backend endpoints, and DOM rendering helpers that use `textContent` only. Persist only the session token in `sessionStorage`. Add Node built-in tests with a small fake DOM that exercise the inline script, plus pytest static-contract tests and FastAPI `TestClient` integration tests using the existing fakes.

## 2. Files

| File | New or changed | What it does |
|---|---|---|
| `web/index.html` | Changed | Complete customer web chat: login, chat, sources, ticket card, tickets view, new chat, talk to a person, logout, responsive CSS, safe error handling. |
| `web/package.json` | New | Zero-dependency scripts: `build` runs the static page check and `test` runs the Node frontend tests. |
| `web/scripts/check-page.mjs` | New | Frontend build/static check: extracts the inline script, syntax-checks it, and verifies required element IDs/endpoints/secrets absence. |
| `web/tests/web-chat.test.mjs` | New | Node `node:test` frontend behavior tests for W1–W8 and error handling using a fake DOM and fake `fetch`. |
| `tests/test_web_chat_frontend.py` | New | Pytest static contract checks for the page structure, labels, responsive meta/CSS, endpoints, secret absence, and safe rendering. |
| `tests/test_web_chat_api.py` | New | Pytest backend integration tests using `TestClient(create_app(...fakes...))` for login, chat with sources, handover ticket, tickets with staff reply, logout, 401, and 429. |
| `specs/07-customer-web-chat/spec.md` | New | Requirements and acceptance criteria for W1–W8. |
| `specs/07-customer-web-chat/plan.md` | New | This plan. |
| `specs/07-customer-web-chat/tasks.md` | New | Ordered implementation and verification tasks. |

No backend code is changed; the existing `/api/login`, `/api/logout`, `/api/chat`, and `/api/tickets` endpoints are used as delivered.

## 3. Data

Frontend state (in memory unless noted):

```js
{
  token: string,          // mirrored in sessionStorage key "qb_session_token"
  chatId: "chat-...",     // new random-ish id per chat/new chat
  busy: false             // true while login/chat/tickets request is pending
}
```

Backend response shapes consumed (no other fields trusted):

- `POST /api/login` -> `{ "token": "...", "customer_id": "C-101", "name": "..." }`
- `POST /api/chat` -> `{ "chat_id": "...", "reply": "...", "sources": ["Refund policy › Fresh items"], "ticket": { "ticket_id": "T-0001", "status": "open" } | null }`
- `GET /api/tickets` -> `{ "tickets": [{ "ticket_id", "status", "summary", "order_id", "staff_reply" }] }`
- `POST /api/logout` -> `{ "ok": true }`
- Errors -> `{ "detail": "..." }` with status 401, 429, 5xx.

## 4. Functions

| Function | Input | Output | Rules |
|---|---|---|---|
| `getApiBase()` | none | Base URL string without trailing slash | W8; `window.QUICKBASKET_API_BASE` > `<meta name="api-base">` > `http://localhost:8000`. |
| `apiRequest(path, options)` | path, `{method, body, auth}` | Parsed JSON or throws `{status, message}` | W8; only allowed endpoint paths; adds `Authorization: Bearer <token>` when `auth`; parses JSON/text safely. |
| `handleLogin()` | form DOM values | void/promise | W1; posts `/api/login`, stores token in ``sessionStorage on success, shows clear failure message on 401/429/server/network. |
| `handleLogout()` | none | void/promise | W7; posts `/api/logout`, always clears token/state, returns to login. |
| `sendMessage(forcedText?)` | optional string | void/promise | W2–W4, W6; appends user message, disables composer, shows typing, posts `/api/chat`, renders reply+sources+ticket, handles 401/429/server/network, always restores composer. |
| `startNewChat()` | none | void | W7; clears transcript, creates a new `chatId`, keeps session. |
| `loadTickets()` | none | void/promise | W5; GET `/api/tickets`, renders ticket ID/status/summary/order/staff reply, no internal notes. |
| `appendAssistantMessage(reply, sources)` | string, string[] | DOM nodes | W3; reply text and each source rendered under the same assistant bubble once. |
| `appendTicket(ticket)` | `{ticket_id, status}` | DOM node | W4; only backend values shown. |
| `setComposerBusy(busy)` / `showTyping(show)` | boolean | void | W2; disables Send/input and toggles typing note. |
| `handleSessionExpired(message)` | string | void | Error-a; clears token/state, shows login with message. |

## 5. Screens

1. **Login screen** (`#login-screen`)
   - Customer ID input (`#login-customer-id`), last 4 digits input (`#login-last4`, password-style, maxlength 4), Log in button (`#login-btn`), inline alert (`#login-error`, `role="alert"`).
   - Hint text; pressing Enter in either field submits.
2. **Chat screen** (`#chat-screen`)
   - Scrollable conversation panel (`#chat-panel`) with user bubbles, assistant bubbles containing reply text plus a sources list under it, ticket cards, system/error notes, and a typing note while waiting.
   - Composer row: text input (`#chat-input`) + Send button (`#send-btn`).
   - Action row: New chat (`#new-chat-btn`), My tickets (`#my-tickets-btn`), Talk to a person (`#talk-human-btn`), Log out (`#logout-btn`).
3. **Tickets screen** (`#tickets-screen`)
   - Back button (`#back-to-chat-btn`), title "My tickets", list (`#tickets-list`) with loading, empty, error, and ticket cards showing status + staff reply.

Responsive CSS: viewport meta, max-width 600px desktop container, flex column layout with fixed header and composer, wrapping action buttons, `@media (max-width: 480px)` adjustments, `overflow-wrap: anywhere`, `height: 100dvh` with fallback.

## 6. Test plan

| Test name | Checks criterion | Test file |
|---|---|---|
| Node: `W1 login screen fields and failed login message` | W1-a, W1-b, W1-c | `web/tests/web-chat.test.mjs` |
| Node: `W1 successful login stores token and opens chat` | W1-d | `web/tests/web-chat.test.mjs` |
| Node: `W2 send disables Send, shows typing and restores` | W2-a–W2-d | `web/tests/web-chat.test.mjs` |
| Node: `W3 sources show under assistant reply once` | W3-a, W3-b | `web/tests/web-chat.test.mjs` |
| Node: `W4 ticket number and status shown from backend` | W4-a | `web/tests/web-chat.test.mjs` |
| Node: `W5 My tickets shows status and staff reply, not internal note` | W5-a–W5-c | `web/tests/web-chat.test.mjs` |
| Node: `W6 Talk to a person sends request and shows ticket` | W6-a | `web/tests/web-chat.test.mjs` |
| Node: `W7 New chat clears transcript and changes chat id` | W7-a | `web/tests/web-chat.test.mjs` |
| Node: `W7 Logout clears token even when request fails` | W7-b, W7-c | `web/tests/web-chat.test.mjs` |
| Node: `Error handling for 401, 429 and server failure` | Error-a–Error-c | `web/tests/web-chat.test.mjs` |
| Node: `W8 no secrets, backend endpoints only, responsive markup` | W8-a–W8-c | `web/tests/web-chat.test.mjs` |
| `test_W1_login_screen_and_clear_failure_message` etc. static IDs/labels | W1-a, W2-a, W5, W6, W7, W8-c | `tests/test_web_chat_frontend.py` |
| `test_W8_no_secrets_and_only_backend_endpoints` | W8-a, W8-b | `tests/test_web_chat_frontend.py` |
| `test_web_api_login_failure_and_lockout` | W1-b, W1-c, A1 | `tests/test_web_chat_api.py` |
| `test_web_api_login_success_token` | W1-d | `tests/test_web_chat_api.py` |
| `test_web_api_chat_returns_reply_and_sources` | W2-b, W3-a, W3-b | `tests/test_web_chat_api.py` |
| `test_web_api_talk_to_person_creates_ticket_and_shows_ticket` | W4-a, W6-a | `tests/test_web_chat_api.py` |
| `test_web_api_tickets_include_status_and_staff_reply_only` | W5-a–W5-c | `tests/test_web_chat_api.py` |
| `test_web_api_logout_invalidates_token` | W7-b, Error-a | `tests/test_web_chat_api.py` |
| `test_web_api_chat_unauthorized_and_rate_limited` | Error-a, Error-b | `tests/test_web_chat_api.py` |

## 7. Risks

- **Token in browser storage:** `sessionStorage` is readable by same-origin script; mitigate by escaping all dynamic output (no `innerHTML`), no external scripts, no token logging, and clearing on logout/401.
- **Backend URL configuration:** default `http://localhost:8000` matches the FastAPI dev command; deployment can override via `<meta name="api-base">` or `window.QUICKBASKET_API_BASE`; CORS is controlled by backend `FRONTEND_ORIGIN`.
- **Fake DOM drift:** the Node tests build a minimal DOM and may not model every browser behavior; static pytest checks and manual browser validation cover markup/CSS; API behavior is covered by FastAPI TestClient.
- **No Node in CI:** Python static tests cover the frontend contract in CI; Node frontend tests are run locally and require Node (already available in this environment).
- **Duplicate ticket text:** backend appends ticket info to the reply and also returns `ticket`; the UI renders the backend reply unchanged plus a ticket card, so the user cannot miss the number/status.
