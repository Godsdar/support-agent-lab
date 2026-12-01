import { existsSync } from "node:fs";
import path from "node:path";
import { Readable } from "node:stream";
import { fileURLToPath } from "node:url";
import cookie from "@fastify/cookie";
import fastifyStatic from "@fastify/static";
import Fastify, {
  type FastifyInstance,
  type FastifyReply,
  type FastifyRequest,
} from "fastify";

export const COOKIE_NAME = "qc_session";
export const CSRF_HEADER = "x-qc-csrf";

const MAX_BODY_BYTES = 1_048_576;
const DEFAULT_COOKIE_MAX_AGE = 60 * 60;

const CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self'",
  "img-src 'self' data:",
  "font-src 'self'",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

export interface BuildServerOptions {
  /** Base URL of the FastAPI backend. */
  backendUrl: string;
  /** Mark the session cookie `Secure` (set when served over HTTPS). */
  cookieSecure?: boolean;
  /** Directory with the built SPA. Defaults to dist/client when it exists. */
  staticDir?: string;
  /** Enable Fastify's request logger. */
  logger?: boolean;
}

interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in?: number;
}

function resolveStaticDir(explicit?: string): string | null {
  if (explicit) return existsSync(explicit) ? explicit : null;
  const here = path.dirname(fileURLToPath(import.meta.url));
  const candidates = [
    path.resolve(here, "../client"), // dist/server -> dist/client
    path.resolve(here, "../dist/client"), // server -> dist/client (tsx dev)
  ];
  return candidates.find((dir) => existsSync(dir)) ?? null;
}

export function buildServer(opts: BuildServerOptions): FastifyInstance {
  const backend = opts.backendUrl.replace(/\/+$/, "");
  const secure = opts.cookieSecure ?? false;
  const app = Fastify({ logger: opts.logger ?? false });

  app.register(cookie);

  app.addHook("onSend", async (_request, reply) => {
    reply.header("x-content-type-options", "nosniff");
    reply.header("referrer-policy", "same-origin");
    reply.header("content-security-policy", CSP);
  });

  const clearSession = (reply: FastifyReply) => {
    reply.clearCookie(COOKIE_NAME, {
      path: "/",
      httpOnly: true,
      sameSite: "strict",
      secure,
    });
  };

  const requireCsrf = async (request: FastifyRequest, reply: FastifyReply) => {
    if (request.headers[CSRF_HEADER] !== "1") {
      return reply.code(403).send({ error: "csrf_required" });
    }
    return undefined;
  };

  app.get("/healthz", async () => ({ status: "ok" }));

  // ---- BFF session endpoints -------------------------------------------

  app.post("/bff/login", async (request, reply) => {
    const body = request.body as { email?: unknown; password?: unknown } | null;
    const email = typeof body?.email === "string" ? body.email : "";
    const password = typeof body?.password === "string" ? body.password : "";
    if (!email || !password) {
      return reply.code(401).send({ error: "invalid_credentials" });
    }

    let tokenRes: Response;
    try {
      tokenRes = await fetch(`${backend}/auth/token`, {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ username: email, password }),
      });
    } catch (err) {
      request.log.error({ err }, "backend unreachable during login");
      return reply.code(502).send({ error: "upstream_unavailable" });
    }
    if (tokenRes.status === 401 || tokenRes.status === 400 || tokenRes.status === 422) {
      await tokenRes.body?.cancel();
      return reply.code(401).send({ error: "invalid_credentials" });
    }
    if (!tokenRes.ok) {
      await tokenRes.body?.cancel();
      return reply.code(502).send({ error: "upstream_error" });
    }

    const token = (await tokenRes.json().catch(() => null)) as TokenResponse | null;
    if (!token?.access_token) {
      return reply.code(502).send({ error: "upstream_error" });
    }

    let meRes: Response;
    try {
      meRes = await fetch(`${backend}/auth/me`, {
        headers: { authorization: `Bearer ${token.access_token}` },
      });
    } catch (err) {
      request.log.error({ err }, "backend unreachable during login");
      return reply.code(502).send({ error: "upstream_unavailable" });
    }
    if (!meRes.ok) {
      await meRes.body?.cancel();
      return reply.code(502).send({ error: "upstream_error" });
    }
    const me = (await meRes.json()) as unknown;

    const maxAge =
      typeof token.expires_in === "number" && token.expires_in > 0
        ? Math.floor(token.expires_in)
        : DEFAULT_COOKIE_MAX_AGE;
    reply.setCookie(COOKIE_NAME, token.access_token, {
      httpOnly: true,
      sameSite: "strict",
      path: "/",
      secure,
      maxAge,
    });
    reply.header("cache-control", "no-store");
    return me;
  });

  app.post("/bff/logout", { preHandler: requireCsrf }, async (_request, reply) => {
    clearSession(reply);
    return reply.code(204).send();
  });

  app.get("/bff/me", async (request, reply) => {
    reply.header("cache-control", "no-store");
    const token = request.cookies[COOKIE_NAME];
    if (!token) return reply.code(401).send({ error: "not_authenticated" });
    try {
      const res = await fetch(`${backend}/auth/me`, {
        headers: { authorization: `Bearer ${token}` },
      });
      if (res.status === 401) {
        await res.body?.cancel();
        clearSession(reply);
        return reply.code(401).send({ error: "not_authenticated" });
      }
      if (!res.ok) {
        await res.body?.cancel();
        return reply.code(502).send({ error: "upstream_error" });
      }
      return (await res.json()) as unknown;
    } catch (err) {
      request.log.error({ err }, "backend unreachable");
      return reply.code(502).send({ error: "upstream_unavailable" });
    }
  });

  // ---- /api/* streaming reverse proxy ----------------------------------

  app.register(async (api) => {
    // Hand the request body through untouched (JSON, forms, anything).
    api.removeAllContentTypeParsers();
    api.addContentTypeParser("*", (_request, payload, done) => done(null, payload));

    api.addHook("preHandler", async (request, reply) => {
      const safe = request.method === "GET" || request.method === "HEAD";
      if (!safe) return requireCsrf(request, reply);
      return undefined;
    });

    api.route({
      method: ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"],
      url: "/api/*",
      handler: async (request, reply) => {
        const token = request.cookies[COOKIE_NAME];
        if (!token) return reply.code(401).send({ error: "not_authenticated" });

        const hasBody = request.method !== "GET" && request.method !== "HEAD";
        const declared = Number(request.headers["content-length"] ?? 0);
        if (hasBody && declared > MAX_BODY_BYTES) {
          return reply.code(413).send({ error: "payload_too_large" });
        }

        const target = backend + request.url.slice("/api".length);
        const headers: Record<string, string> = { authorization: `Bearer ${token}` };
        for (const name of ["content-type", "accept"] as const) {
          const value = request.headers[name];
          if (typeof value === "string") headers[name] = value;
        }

        const controller = new AbortController();
        reply.raw.on("close", () => {
          if (!reply.raw.writableFinished) controller.abort();
        });

        const init: RequestInit & { duplex?: "half" } = {
          method: request.method,
          headers,
          signal: controller.signal,
          redirect: "manual",
        };
        if (hasBody) {
          init.body = Readable.toWeb(request.raw) as unknown as ReadableStream;
          init.duplex = "half";
        }

        let upstream: Response;
        try {
          upstream = await fetch(target, init);
        } catch (err) {
          if (controller.signal.aborted) return reply;
          request.log.error({ err }, "backend unreachable");
          return reply.code(502).send({ error: "upstream_unavailable" });
        }

        if (upstream.status === 401) clearSession(reply);

        reply.code(upstream.status);
        const contentType = upstream.headers.get("content-type");
        if (contentType) reply.header("content-type", contentType);
        const disposition = upstream.headers.get("content-disposition");
        if (disposition) reply.header("content-disposition", disposition);

        if (contentType?.toLowerCase().startsWith("text/event-stream")) {
          reply.header("cache-control", "no-cache");
          reply.header("x-accel-buffering", "no");
        } else {
          reply.header("cache-control", "no-store");
        }

        if (!upstream.body || request.method === "HEAD") {
          return reply.send();
        }
        const stream = Readable.fromWeb(upstream.body as never);
        stream.on("error", () => {
          // Upstream aborted mid-stream (client left or backend died).
          reply.raw.destroy();
        });
        return reply.send(stream);
      },
    });
  });

  // ---- Static SPA + fallback --------------------------------------------

  const staticDir = resolveStaticDir(opts.staticDir);
  if (staticDir) {
    app.register(fastifyStatic, {
      root: staticDir,
      cacheControl: false,
      setHeaders: (res, filePath) => {
        const immutable = filePath.includes(`${path.sep}assets${path.sep}`);
        res.header(
          "cache-control",
          immutable ? "public, max-age=31536000, immutable" : "no-cache",
        );
      },
    });
  }

  app.setNotFoundHandler(async (request, reply) => {
    const isGet = request.method === "GET" || request.method === "HEAD";
    const pathname = request.url.split("?")[0] ?? "";
    const isApi =
      pathname === "/api" ||
      pathname.startsWith("/api/") ||
      pathname === "/bff" ||
      pathname.startsWith("/bff/");
    const looksLikeFile = /\.[a-z0-9]+$/i.test(pathname);
    if (staticDir && isGet && !isApi && !looksLikeFile) {
      return reply.type("text/html; charset=utf-8").header("cache-control", "no-cache").sendFile("index.html");
    }
    return reply.code(404).send({ error: "not_found" });
  });

  return app;
}
