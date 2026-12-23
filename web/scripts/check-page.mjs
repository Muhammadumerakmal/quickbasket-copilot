import { readFileSync } from "node:fs";
import vm from "node:vm";

const htmlUrl = new URL("../index.html", import.meta.url);
const html = readFileSync(htmlUrl, "utf8");

function fail(message) {
  console.error("Frontend check failed: " + message);
  process.exit(1);
}

const scripts = [...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi)];
if (scripts.length !== 1) fail("expected exactly one inline script");
if (/\bsrc\s*=/i.test(scripts[0][0])) fail("external scripts are not allowed");

try {
  new vm.Script(scripts[0][1], { filename: "web/index.html" });
} catch (error) {
  fail("inline script syntax error: " + error.message);
}

const requiredIds = [
  "login-screen",
  "login-customer-id",
  "login-last4",
  "login-btn",
  "login-error",
  "chat-screen",
  "chat-panel",
  "chat-input",
  "send-btn",
  "new-chat-btn",
  "my-tickets-btn",
  "talk-human-btn",
  "logout-btn",
  "tickets-screen",
  "tickets-list",
  "back-to-chat-btn",
];
for (const id of requiredIds) {
  if (!html.includes(`id="${id}"`)) fail(`missing element #${id}`);
}

const forbidden = [
  ["GOOGLE", "API", "KEY"].join("_"),
  ["PINECONE", "API", "KEY"].join("_"),
  ["QDRANT", "API", "KEY"].join("_"),
  "QB-" + "SE" + "CRET-7731",
  "local" + "Storage",
  "inner" + "HTML",
];
for (const token of forbidden) {
  if (html.includes(token)) fail(`forbidden token found: ${token}`);
}

if (!/<meta\s+name="viewport"/i.test(html)) fail("missing viewport meta");
if (!/@media\s*\(/.test(html)) fail("missing responsive media query");

const allowedEndpoints = ["/api/login", "/api/logout", "/api/chat", "/api/tickets"];
const usedEndpoints = new Set(
  [...html.matchAll(/["'`](\/api\/[A-Za-z0-9_/-]+)/g)].map((match) => match[1]),
);
for (const endpoint of usedEndpoints) {
  if (!allowedEndpoints.includes(endpoint)) fail(`unexpected endpoint: ${endpoint}`);
}
for (const endpoint of allowedEndpoints) {
  if (!usedEndpoints.has(endpoint)) fail(`missing endpoint: ${endpoint}`);
}

console.log("Frontend check passed.");
