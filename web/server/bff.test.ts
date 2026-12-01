import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import type { FastifyInstance } from "fastify";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { buildServer } from "./app.js";

const TOKEN = "stub-jwt-token-abc";

let stub: Server;
let backendUrl: string;
let app: FastifyInstance;
let appUrl: string;
const seenAuth: (string | undefined)[] = [];

async function readBody(req: IncomingMessage): Promise<string> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) chunks.push(chunk as Buffer);
  return Buffer.concat(chunks).toString("utf8");
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

beforeAll(async () => {
  stub = createServer(async (req, res) => {
    const url = new URL(req.url ?? "/", "http://stub");
    if (req.method === "POST" && url.pathname === "/auth/token") {
      const form = new URLSearchParams(await readBody(req));
      if (form.get("username") === "demo@example.com" && form.get("password") === "secret") {
        res.writeHead(200, { "content-type": "application/json" });
        res.end(JSON.stringify({ access_token: TOKEN, token_type: "bearer", expires_in: 1800 }));
      } else {
        res.writeHead(401, { "content-type": "application/json" });
        res.end(JSON.stringify({ detail: "bad credentials" }));
      }
      return;
    }
    if (url.pathname === "/auth/me") {
      if (req.headers.authorization === `Bearer ${TOKEN}`) {
        res.writeHead(200, { "content-type": "application/json" });
        res.end(JSON.stringify({ email: "demo@example.com", role: "user" }));
      } else {
        res.writeHead(401).end();
      }
      return;
    }
    if (req.method === "POST" && url.pathname === "/chat/stream") {
      seenAuth.push(req.headers.authorization);
      const body = JSON.parse(await readBody(req)) as { question: string };
      res.writeHead(200, { "content-type": "text/event-stream" });
      res.write(": ping\r\n\r\n");
      res.write(
        `event: tool_call\r\ndata: ${JSON.stringify({ id: "t1", name: "search", input: { q: body.question } })}\r\n\r\n`,
      );
      await sleep(150);
      res.write(`event: answer_delta\r\ndata: ${JSON.stringify({ text: "Hello" })}\r\n\r\n`);
      await sleep(150);
      res.write(`event: done\r\ndata: ${JSON.stringify({ trace_id: "x" })}\r\n\r\n`);
      res.end();
      return;
    }
    if (url.pathname === "/documents") {
      seenAuth.push(req.headers.authorization);
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({ query: url.search }));
      return;
    }
    res.writeHead(404).end();
  });
  await new Promise<void>((r) => stub.listen(0, "127.0.0.1", r));
  backendUrl = `http://127.0.0.1:${(stub.address() as AddressInfo).port}`;

  app = buildServer({ backendUrl, staticDir: "/nonexistent" });
  appUrl = await app.listen({ port: 0, host: "127.0.0.1" });
});

afterAll(async () => {
  await app.close();
  await new Promise<void>((r) => {
    stub.closeAllConnections();
    stub.close(() => r());
  });
});

async function login(): Promise<string> {
  const res = await fetch(`${appUrl}/bff/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email: "demo@example.com", password: "secret" }),
  });
  expect(res.status).toBe(200);
  const setCookie = res.headers.get("set-cookie") ?? "";
  return setCookie.split(";")[0] ?? "";
}

describe("BFF", () => {
  it("login sets an httpOnly SameSite=Strict cookie and never returns the token", async () => {
    const res = await fetch(`${appUrl}/bff/login`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "demo@example.com", password: "secret" }),
    });
    expect(res.status).toBe(200);
    const text = await res.text();
    expect(text).not.toContain(TOKEN);
    expect(JSON.parse(text)).toEqual({ email: "demo@example.com", role: "user" });

    const cookie = res.headers.get("set-cookie") ?? "";
    expect(cookie).toContain(`qc_session=${TOKEN}`);
    expect(cookie).toMatch(/HttpOnly/i);
    expect(cookie).toMatch(/SameSite=Strict/i);
    expect(cookie).toMatch(/Path=\//);
    expect(cookie).toMatch(/Max-Age=1800/i);
    expect(cookie).not.toMatch(/Secure/i);
  });

  it("login with bad credentials returns 401 invalid_credentials", async () => {
    const res = await fetch(`${appUrl}/bff/login`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "demo@example.com", password: "nope" }),
    });
    expect(res.status).toBe(401);
    expect(await res.json()).toEqual({ error: "invalid_credentials" });
    expect(res.headers.get("set-cookie")).toBeNull();
  });

  it("marks the cookie Secure when configured", async () => {
    const secureApp = buildServer({ backendUrl, cookieSecure: true, staticDir: "/nonexistent" });
    const res = await secureApp.inject({
      method: "POST",
      url: "/bff/login",
      payload: { email: "demo@example.com", password: "secret" },
    });
    expect(res.headers["set-cookie"]).toMatch(/Secure/i);
    await secureApp.close();
  });

  it("/bff/me works with the cookie and 401s without", async () => {
    const cookie = await login();
    const ok = await fetch(`${appUrl}/bff/me`, { headers: { cookie } });
    expect(ok.status).toBe(200);
    expect(await ok.json()).toEqual({ email: "demo@example.com", role: "user" });
    const anon = await fetch(`${appUrl}/bff/me`);
    expect(anon.status).toBe(401);
  });

  it("/api/* without a cookie is 401", async () => {
    const res = await fetch(`${appUrl}/api/documents`);
    expect(res.status).toBe(401);
    expect(await res.json()).toEqual({ error: "not_authenticated" });
  });

  it("non-GET /api/* without the CSRF header is 403", async () => {
    const cookie = await login();
    const res = await fetch(`${appUrl}/api/chat/stream`, {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ question: "hi" }),
    });
    expect(res.status).toBe(403);
  });

  it("logout without the CSRF header is 403", async () => {
    const res = await fetch(`${appUrl}/bff/logout`, { method: "POST" });
    expect(res.status).toBe(403);
  });

  it("forwards the bearer token and query string to the backend", async () => {
    const cookie = await login();
    seenAuth.length = 0;
    const res = await fetch(`${appUrl}/api/documents?x=1&y=two`, { headers: { cookie } });
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ query: "?x=1&y=two" });
    expect(seenAuth).toEqual([`Bearer ${TOKEN}`]);
  });

  it("streams SSE events through the proxy incrementally", async () => {
    const cookie = await login();
    seenAuth.length = 0;
    const started = Date.now();
    const res = await fetch(`${appUrl}/api/chat/stream`, {
      method: "POST",
      headers: { cookie, "content-type": "application/json", "x-qc-csrf": "1" },
      body: JSON.stringify({ question: "hello?", mode: "hybrid", top_k: 5 }),
    });
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toContain("text/event-stream");
    expect(res.headers.get("cache-control")).toBe("no-cache");
    expect(res.headers.get("x-accel-buffering")).toBe("no");
    expect(seenAuth).toEqual([`Bearer ${TOKEN}`]);

    const reader = res.body!.getReader();
    const decoder = new TextDecoder();
    const arrivals: { at: number; text: string }[] = [];
    let all = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const text = decoder.decode(value, { stream: true });
      all += text;
      arrivals.push({ at: Date.now() - started, text });
    }
    expect(all).toContain("event: tool_call");
    expect(all).toContain('"q":"hello?"');
    expect(all).toContain("event: answer_delta");
    expect(all).toContain("event: done");
    // The first event must arrive well before the last one has been produced.
    const first = arrivals.find((a) => a.text.includes("event: tool_call"));
    const last = arrivals.find((a) => a.text.includes("event: done"));
    expect(first).toBeDefined();
    expect(last).toBeDefined();
    expect(last!.at - first!.at).toBeGreaterThanOrEqual(200);
  });

  it("logout clears the cookie", async () => {
    const cookie = await login();
    const res = await fetch(`${appUrl}/bff/logout`, {
      method: "POST",
      headers: { cookie, "x-qc-csrf": "1" },
    });
    expect(res.status).toBe(204);
    const cleared = res.headers.get("set-cookie") ?? "";
    expect(cleared).toMatch(/^qc_session=;/);
    expect(cleared).toMatch(/Max-Age=0|Expires=Thu, 01 Jan 1970/i);
  });

  it("sets security headers and serves healthz", async () => {
    const res = await fetch(`${appUrl}/healthz`);
    expect(await res.json()).toEqual({ status: "ok" });
    expect(res.headers.get("x-content-type-options")).toBe("nosniff");
    expect(res.headers.get("referrer-policy")).toBe("same-origin");
    expect(res.headers.get("content-security-policy")).toContain("default-src 'self'");
  });
});
