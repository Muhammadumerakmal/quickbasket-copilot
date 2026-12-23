import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const HTML = readFileSync(new URL("../index.html", import.meta.url), "utf8");

function extractScript(html) {
  const matches = [...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi)];
  assert.equal(matches.length, 1, "index.html must have exactly one inline script");
  assert.doesNotMatch(matches[0][0], /\bsrc\s*=/i, "inline script must not load external code");
  return matches[0][1];
}

class FakeClassList {
  constructor(initial = []) {
    this.names = new Set(initial);
  }
  add(...names) {
    for (const name of names) this.names.add(name);
  }
  remove(...names) {
    for (const name of names) this.names.delete(name);
  }
  contains(name) {
    return this.names.has(name);
  }
}

class FakeElement {
  constructor(id = "", tag = "div", classes = []) {
    this.id = id;
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parent = null;
    this.classList = new FakeClassList(classes);
    this.textContent = "";
    this.value = "";
    this.disabled = false;
    this.hidden = false;
    this.style = {};
    this.listeners = new Map();
    this.attributes = new Map();
    this.scrollTop = 0;
    this.scrollHeight = 0;
  }
  appendChild(child) {
    if (child.parent) child.remove();
    child.parent = this;
    this.children.push(child);
    return child;
  }
  remove() {
    if (!this.parent) return;
    this.parent.children = this.parent.children.filter((child) => child !== this);
    this.parent = null;
  }
  replaceChildren(...children) {
    for (const child of this.children) child.parent = null;
    this.children = [];
    for (const child of children) this.appendChild(child);
  }
  addEventListener(type, listener) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(listener);
  }
  async dispatch(type, event = {}) {
    const safeEvent = { preventDefault() {}, ...event };
    const results = [];
    for (const listener of this.listeners.get(type) || []) {
      results.push(listener(safeEvent));
    }
    await Promise.all(results);
  }
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }
  focus() {}
  text() {
    let out = typeof this.textContent === "string" ? this.textContent : "";
    for (const child of this.children) out += child.text();
    return out;
  }
}

function buildDocument(html) {
  const elements = new Map();
  const screens = [];
  let meta = null;
  const tagPattern = /<([a-zA-Z0-9]+)\b([^>]*)>/g;
  for (const match of html.matchAll(tagPattern)) {
    const tag = match[1].toLowerCase();
    const attrs = match[2];
    const idMatch = attrs.match(/\bid="([^"]*)"/);
    const classMatch = attrs.match(/\bclass="([^"]*)"/);
    if (idMatch) {
      const classes = classMatch ? classMatch[1].split(/\s+/).filter(Boolean) : [];
      const element = new FakeElement(idMatch[1], tag, classes);
      elements.set(idMatch[1], element);
      if (classes.includes("screen")) screens.push(element);
    }
    if (tag === "meta") {
      const nameMatch = attrs.match(/\bname="([^"]*)"/);
      if (nameMatch && nameMatch[1] === "api-base") {
        const contentMatch = attrs.match(/\bcontent="([^"]*)"/);
        meta = new FakeElement("", "meta", []);
        meta.content = contentMatch ? contentMatch[1] : "";
        meta.name = "api-base";
      }
    }
  }
  const document = {
    getElementById: (id) => elements.get(id) || null,
    querySelectorAll: (selector) => (selector === ".screen" ? screens : []),
    querySelector: (selector) => {
      if (selector === 'meta[name="api-base"]') return meta;
      return null;
    },
    createElement: (tag) => new FakeElement("", tag, []),
  };
  return { document, elements, screens };
}

function makeResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async text() {
      if (body === undefined) return "";
      return typeof body === "string" ? body : JSON.stringify(body);
    },
    async json() {
      return typeof body === "string" ? JSON.parse(body) : body;
    },
  };
}

function createFetch(handler) {
  const calls = [];
  const fetchFn = async (url, options = {}) => {
    calls.push({ url, options });
    return handler(url, options);
  };
  fetchFn.calls = calls;
  return fetchFn;
}

function createApp({ fetchHandler, storedToken = "", apiBase = "" } = {}) {
  const { document, elements, screens } = buildDocument(HTML);
  const storage = new Map();
  const sessionStorage = {
    getItem: (key) => (storage.has(key) ? storage.get(key) : null),
    setItem: (key, value) => storage.set(key, String(value)),
    removeItem: (key) => storage.delete(key),
    clear: () => storage.clear(),
  };
  if (storedToken) sessionStorage.setItem("qb_session_token", storedToken);
  const windowObject = {
    sessionStorage,
    QUICKBASKET_API_BASE: apiBase,
    location: { protocol: "http:", origin: "http://localhost:3000", port: "3000" },
  };
  windowObject.window = windowObject;
  const fetchFn = createFetch(fetchHandler);
  const sandbox = {
    window: windowObject,
    document,
    sessionStorage,
    location: windowObject.location,
    fetch: fetchFn,
    console: { log() {}, warn() {}, error() {} },
  };
  const script = extractScript(HTML);
  vm.runInNewContext(script, sandbox, { filename: "web/index.html" });
  const app = {
    document,
    window: windowObject,
    fetch: fetchFn,
    calls: fetchFn.calls,
    screens,
    el: (id) => {
      const element = elements.get(id);
      assert.ok(element, `missing element #${id}`);
      return element;
    },
    textOf: (id) => app.el(id).text(),
    find: (root, predicate) => {
      const found = [];
      const walk = (node) => {
        if (predicate(node)) found.push(node);
        for (const child of node.children) walk(child);
      };
      walk(root);
      return found;
    },
  };
  return app;
}

async function login(app, customerId = "C-101", last4 = "4567") {
  app.el("login-customer-id").value = customerId;
  app.el("login-last4").value = last4;
  await app.el("login-btn").dispatch("click");
}

function routeFetch(routes) {
  return (url, options) => {
    for (const [suffix, handler] of routes) {
      if (url.endsWith(suffix)) {
        const result = typeof handler === "function" ? handler(url, options) : handler;
        if (result instanceof Error) throw result;
        return result;
      }
    }
    return makeResponse(404, { detail: "Not found" });
  };
}

test("W1 login screen fields and clear failure message", async () => {
  const app = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(401, { detail: "Wrong customer ID or digits." })],
    ]),
  });
  assert.equal(app.el("login-screen").classList.contains("active"), true);
  assert.equal(app.el("chat-screen").classList.contains("active"), false);
  assert.match(HTML, /Customer ID/);
  assert.match(HTML, /Last 4 digits of your phone/);

  await login(app, "C-999", "4567");

  const error = app.el("login-error");
  assert.equal(error.hidden, false);
  assert.equal(error.textContent, "Wrong customer ID or digits.");
  assert.equal(app.el("login-screen").classList.contains("active"), true);
  assert.equal(app.el("chat-screen").classList.contains("active"), false);
  assert.equal(app.window.sessionStorage.getItem("qb_session_token"), null);
  const loginCall = app.calls.find((call) => call.url.endsWith("/api/login"));
  assert.ok(loginCall);
  assert.equal(loginCall.url, "http://localhost:8000/api/login");
  assert.deepEqual(JSON.parse(loginCall.options.body), {
    customer_id: "C-999",
    last4: "4567",
  });
});

test("W1 locked login shows backend lockout message", async () => {
  const detail = "Too many wrong login attempts. Please wait 10 minutes and try again.";
  const app = createApp({
    fetchHandler: routeFetch([["/api/login", makeResponse(429, { detail })]]),
  });
  await login(app, "C-101", "0000");
  assert.equal(app.el("login-error").textContent, detail);
  assert.equal(app.el("login-error").hidden, false);
  assert.equal(app.window.sessionStorage.getItem("qb_session_token"), null);
});

test("W1 successful login stores token and opens chat", async () => {
  const app = createApp({
    fetchHandler: routeFetch([
      [
        "/api/login",
        makeResponse(200, { token: "tok-123", customer_id: "C-101", name: "Ayesha" }),
      ],
    ]),
  });
  await login(app);
  assert.equal(app.window.sessionStorage.getItem("qb_session_token"), "tok-123");
  assert.equal(app.el("login-screen").classList.contains("active"), false);
  assert.equal(app.el("chat-screen").classList.contains("active"), true);
  assert.equal(app.el("send-btn").disabled, false);
  assert.equal(app.el("chat-input").disabled, false);
});

test("W2 send disables Send, shows typing, blocks duplicates and restores", async () => {
  let resolveChat;
  const chatGate = new Promise((resolve) => {
    resolveChat = resolve;
  });
  const app = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      ["/api/chat", () => chatGate],
    ]),
  });
  await login(app);
  app.el("chat-input").value = "What is the refund policy?";
  const pending = app.el("send-btn").dispatch("click");

  assert.equal(app.el("send-btn").disabled, true);
  assert.equal(app.el("chat-input").disabled, true);
  assert.match(app.textOf("chat-panel"), /typing/i);
  assert.match(app.textOf("chat-panel"), /What is the refund policy\?/);

  await app.el("send-btn").dispatch("click");
  assert.equal(app.calls.filter((call) => call.url.endsWith("/api/chat")).length, 1);

  resolveChat(
    makeResponse(200, {
      chat_id: "chat-1",
      reply: "Refunds are allowed within 7 days.",
      sources: [],
      ticket: null,
    }),
  );
  await pending;

  assert.equal(app.el("send-btn").disabled, false);
  assert.equal(app.el("chat-input").disabled, false);
  assert.doesNotMatch(app.textOf("chat-panel"), /typing/i);
  assert.match(app.textOf("chat-panel"), /Refunds are allowed within 7 days\./);
  const chatCall = app.calls.find((call) => call.url.endsWith("/api/chat"));
  assert.equal(chatCall.options.headers.Authorization, "Bearer tok-123");
  assert.deepEqual(JSON.parse(chatCall.options.body).message, "What is the refund policy?");
  assert.ok(JSON.parse(chatCall.options.body).chat_id);
});

test("W3 sources render under the assistant reply once", async () => {
  const app = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      [
        "/api/chat",
        makeResponse(200, {
          chat_id: "chat-1",
          reply: "Refunds are allowed within 7 days.",
          sources: ["Refund policy › Fresh items", "Refund policy › Fresh items"],
          ticket: null,
        }),
      ],
    ]),
  });
  await login(app);
  app.el("chat-input").value = "Refund?";
  await app.el("send-btn").dispatch("click");

  const assistantBubbles = app.find(
    app.el("chat-panel"),
    (node) => node.classList.contains("msg") && node.classList.contains("bot"),
  );
  assert.equal(assistantBubbles.length, 1);
  const sourceNodes = app.find(assistantBubbles[0], (node) =>
    node.classList.contains("source"),
  );
  assert.equal(sourceNodes.length, 1);
  assert.equal(sourceNodes[0].textContent, "Refund policy › Fresh items");
  assert.equal(
    app.textOf("chat-panel").split("Refund policy › Fresh items").length - 1,
    1,
  );
});

test("W3 no source section when backend returns none", async () => {
  const app = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      [
        "/api/chat",
        makeResponse(200, {
          chat_id: "chat-1",
          reply: "Hello there.",
          sources: [],
          ticket: null,
        }),
      ],
    ]),
  });
  await login(app);
  app.el("chat-input").value = "Hi";
  await app.el("send-btn").dispatch("click");
  const sourceNodes = app.find(app.el("chat-panel"), (node) =>
    node.classList.contains("sources"),
  );
  assert.equal(sourceNodes.length, 0);
});

test("W4 ticket number and status display from backend response", async () => {
  const app = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      [
        "/api/chat",
        makeResponse(200, {
          chat_id: "chat-1",
          reply: "I have handed this to our team.",
          sources: [],
          ticket: { ticket_id: "T-0001", status: "open" },
        }),
      ],
    ]),
  });
  await login(app);
  app.el("chat-input").value = "My issue is unresolved";
  await app.el("send-btn").dispatch("click");

  const ticketNodes = app.find(app.el("chat-panel"), (node) =>
    node.classList.contains("ticket"),
  );
  assert.equal(ticketNodes.length, 1);
  const ticketText = ticketNodes[0].text();
  assert.match(ticketText, /T-0001/);
  assert.match(ticketText, /open/);
  assert.match(app.textOf("chat-panel"), /T-0001/);
});

test("W5 My tickets shows status and staff reply and never internal note", async () => {
  const app = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      [
        "/api/tickets",
        makeResponse(200, {
          tickets: [
            {
              ticket_id: "T-0001",
              status: "waiting_on_customer",
              summary: "Refund request for QB-1001",
              order_id: "QB-1001",
              staff_reply: "Our team will call you shortly.",
              internal_note: "INTERNAL ONLY DO NOT SHOW",
            },
            {
              ticket_id: "T-0002",
              status: "open",
              summary: "Delivery question",
              order_id: null,
              staff_reply: "",
            },
          ],
        }),
      ],
    ]),
  });
  await login(app);
  await app.el("my-tickets-btn").dispatch("click");

  assert.equal(app.el("tickets-screen").classList.contains("active"), true);
  const listText = app.textOf("tickets-list");
  assert.match(listText, /T-0001/);
  assert.match(listText, /waiting_on_customer/);
  assert.match(listText, /Refund request for QB-1001/);
  assert.match(listText, /Our team will call you shortly\./);
  assert.match(listText, /T-0002/);
  assert.match(listText, /No staff reply yet\./);
  assert.doesNotMatch(listText, /INTERNAL ONLY DO NOT SHOW/);
  const ticketCall = app.calls.find((call) => call.url.endsWith("/api/tickets"));
  assert.equal(ticketCall.options.method, "GET");
  assert.equal(ticketCall.options.headers.Authorization, "Bearer tok-123");

  await app.el("back-to-chat-btn").dispatch("click");
  assert.equal(app.el("chat-screen").classList.contains("active"), true);
});

test("W6 Talk to a person sends a person request and shows ticket", async () => {
  const app = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      [
        "/api/chat",
        makeResponse(200, {
          chat_id: "chat-1",
          reply: "I have connected you with our team.",
          sources: [],
          ticket: { ticket_id: "T-0007", status: "open" },
        }),
      ],
    ]),
  });
  await login(app);
  await app.el("talk-human-btn").dispatch("click");

  const chatCall = app.calls.find((call) => call.url.endsWith("/api/chat"));
  assert.ok(chatCall);
  assert.match(JSON.parse(chatCall.options.body).message, /person/i);
  assert.match(app.textOf("chat-panel"), /T-0007/);
  assert.match(app.textOf("chat-panel"), /open/);
});

test("W7 New chat clears transcript and changes chat id", async () => {
  const app = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      [
        "/api/chat",
        makeResponse(200, {
          chat_id: "chat-1",
          reply: "First reply",
          sources: [],
          ticket: null,
        }),
      ],
    ]),
  });
  await login(app);
  app.el("chat-input").value = "First message";
  await app.el("send-btn").dispatch("click");
  assert.match(app.textOf("chat-panel"), /First reply/);

  await app.el("new-chat-btn").dispatch("click");
  assert.doesNotMatch(app.textOf("chat-panel"), /First reply/);
  assert.match(app.textOf("chat-panel"), /New chat started\./);
  assert.equal(app.window.sessionStorage.getItem("qb_session_token"), "tok-123");

  app.el("chat-input").value = "Second message";
  await app.el("send-btn").dispatch("click");
  const chatCalls = app.calls.filter((call) => call.url.endsWith("/api/chat"));
  assert.equal(chatCalls.length, 2);
  assert.notEqual(
    JSON.parse(chatCalls[0].options.body).chat_id,
    JSON.parse(chatCalls[1].options.body).chat_id,
  );
});

test("W7 Logout calls backend and clears session even on failure", async () => {
  for (const logoutFails of [false, true]) {
    const app = createApp({
      fetchHandler: routeFetch([
        ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
        ["/api/chat", makeResponse(500, { detail: "Internal Server Error" })],
        [
          "/api/logout",
          () => {
            if (logoutFails) throw new Error("offline");
            return makeResponse(200, { ok: true });
          },
        ],
      ]),
    });
    await login(app);
    await app.el("logout-btn").dispatch("click");

    const logoutCall = app.calls.find((call) => call.url.endsWith("/api/logout"));
    assert.ok(logoutCall);
    assert.equal(logoutCall.options.method, "POST");
    assert.equal(logoutCall.options.headers.Authorization, "Bearer tok-123");
    assert.equal(app.window.sessionStorage.getItem("qb_session_token"), null);
    assert.equal(app.el("login-screen").classList.contains("active"), true);
    assert.equal(app.textOf("chat-panel"), "");
  }
});

test("Error handling: 401 returns to login, 429 stays in chat, 500 is safe", async () => {
  const unauthorized = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      ["/api/chat", makeResponse(401, { detail: "Invalid or missing session token." })],
    ]),
  });
  await login(unauthorized);
  unauthorized.el("chat-input").value = "Hi";
  await unauthorized.el("send-btn").dispatch("click");
  assert.equal(unauthorized.el("login-screen").classList.contains("active"), true);
  assert.equal(unauthorized.window.sessionStorage.getItem("qb_session_token"), null);
  assert.equal(unauthorized.el("login-error").hidden, false);
  assert.match(unauthorized.el("login-error").textContent, /session|log in/i);

  const limited = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      [
        "/api/chat",
        makeResponse(429, {
          detail: "Too many messages. Please wait a few minutes and try again.",
        }),
      ],
    ]),
  });
  await login(limited);
  limited.el("chat-input").value = "Hi";
  await limited.el("send-btn").dispatch("click");
  assert.equal(limited.el("chat-screen").classList.contains("active"), true);
  assert.match(limited.textOf("chat-panel"), /Too many messages/);
  assert.equal(limited.el("send-btn").disabled, false);
  assert.doesNotMatch(limited.textOf("chat-panel"), /typing/i);

  const serverError = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      ["/api/chat", makeResponse(500, { detail: "Traceback INTERNAL_ONLY internal error" })],
    ]),
  });
  await login(serverError);
  serverError.el("chat-input").value = "Hi";
  await serverError.el("send-btn").dispatch("click");
  assert.equal(serverError.el("chat-screen").classList.contains("active"), true);
  assert.match(serverError.textOf("chat-panel"), /try again/i);
  assert.doesNotMatch(serverError.textOf("chat-panel"), /Traceback|INTERNAL_ONLY/);
  assert.equal(serverError.el("send-btn").disabled, false);

  const offline = createApp({
    fetchHandler: routeFetch([
      ["/api/login", makeResponse(200, { token: "tok-123", customer_id: "C-101" })],
      [
        "/api/chat",
        () => {
          throw new Error("network down");
        },
      ],
    ]),
  });
  await login(offline);
  offline.el("chat-input").value = "Hi";
  await offline.el("send-btn").dispatch("click");
  assert.match(offline.textOf("chat-panel"), /Could not reach the server/i);
  assert.equal(offline.el("send-btn").disabled, false);
});

test("W8 no credentials, backend endpoints only, responsive markup", () => {
  const forbiddenHtml = new RegExp(
    [
      ["GOOGLE", "API", "KEY"].join("_"),
      ["PINECONE", "API", "KEY"].join("_"),
      ["QDRANT", "API", "KEY"].join("_"),
      "AI" + "za",
      "s" + "k-",
      ["QB", "SE" + "CRET", "7731"].join("-"),
    ].join("|"),
    "i",
  );
  assert.doesNotMatch(HTML, forbiddenHtml);
  assert.doesNotMatch(HTML, new RegExp("\\b" + "sec" + "ret\\b", "i"));
  assert.doesNotMatch(HTML, new RegExp("local" + "Storage"));
  assert.doesNotMatch(HTML, new RegExp("inner" + "HTML"));
  assert.doesNotMatch(HTML, /https:\/\//i);
  assert.doesNotMatch(HTML, /<script[^>]*\bsrc\s*=/i);
  assert.doesNotMatch(HTML, /<link[^>]*\bhref\s*=\s*["']https?:/i);
  assert.match(HTML, /<meta\s+name="viewport"/i);
  assert.match(HTML, /@media\s*\(/);
  const endpoints = new Set([...HTML.matchAll(/["'`](\/api\/[A-Za-z0-9_/-]+)/g)].map((match) => match[1]));
  assert.deepEqual([...endpoints].sort(), [
    "/api/chat",
    "/api/login",
    "/api/logout",
    "/api/tickets",
  ]);
  assert.match(HTML, /sessionStorage/);
  assert.match(HTML, /Authorization/);
  assert.match(HTML, /Bearer /);
});
