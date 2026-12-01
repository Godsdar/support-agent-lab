import { buildServer } from "./app.js";

const port = Number(process.env.PORT ?? 3000);
const host = process.env.HOST ?? "0.0.0.0";

const app = buildServer({
  backendUrl: process.env.BACKEND_URL ?? "http://localhost:8000",
  cookieSecure: process.env.COOKIE_SECURE === "true",
  logger: true,
});

const shutdown = (signal: string) => {
  app.log.info({ signal }, "shutting down");
  app.close().finally(() => process.exit(0));
};
process.on("SIGTERM", () => shutdown("SIGTERM"));
process.on("SIGINT", () => shutdown("SIGINT"));

app.listen({ port, host }).catch((err) => {
  app.log.error(err);
  process.exit(1);
});
