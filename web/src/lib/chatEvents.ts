import type { SseEvent } from "./sse";
import type { ChatEvent } from "./types";

const KNOWN = new Set([
  "tool_call",
  "tool_result",
  "answer_delta",
  "answer_reset",
  "answer",
  "done",
  "error",
]);

/** Turn a raw SSE frame into a typed chat event; unknown or malformed frames yield null. */
export function toChatEvent(frame: SseEvent): ChatEvent | null {
  if (!KNOWN.has(frame.event)) return null;
  let payload: unknown;
  try {
    payload = frame.data ? JSON.parse(frame.data) : {};
  } catch {
    return null;
  }
  if (typeof payload !== "object" || payload === null) return null;
  return { ...(payload as object), type: frame.event } as ChatEvent;
}
