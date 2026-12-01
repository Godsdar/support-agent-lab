import { describe, expect, it } from "vitest";
import { chatReducer, initialChatState, type ChatState } from "./chatReducer";
import type { ChatEvent, FinalAnswer } from "./types";

const run = (events: ChatEvent[], from: ChatState = chatReducer(initialChatState, { type: "start", question: "q?" })) =>
  events.reduce((s, event) => chatReducer(s, { type: "event", event }), from);

const final: FinalAnswer = {
  answer: "Final validated answer.",
  answerable: true,
  confidence: "high",
  citations: [{ chunk_id: "c1", doc_id: "d1", section: "Credits", quote: "10% credit" }],
  follow_up_questions: ["How do I claim?"],
};

describe("chatReducer", () => {
  it("starts in streaming state and clears the previous run", () => {
    const s = chatReducer({ ...initialChatState, text: "old", error: "x" }, { type: "start", question: "new" });
    expect(s).toMatchObject({ status: "streaming", question: "new", text: "", error: null, tools: [] });
  });

  it("accumulates answer deltas", () => {
    const s = run([
      { type: "answer_delta", text: "Hel" },
      { type: "answer_delta", text: "lo " },
      { type: "answer_delta", text: "world" },
    ]);
    expect(s.text).toBe("Hello world");
    expect(s.status).toBe("streaming");
  });

  it("clears the visible text on answer_reset", () => {
    const s = run([
      { type: "answer_delta", text: "draft from turn 1" },
      { type: "answer_reset" },
      { type: "answer_delta", text: "turn 2" },
    ]);
    expect(s.text).toBe("turn 2");
  });

  it("replaces streamed text with the final answer", () => {
    const s = run([
      { type: "answer_delta", text: "streamed draft" },
      { type: "answer", ...final },
    ]);
    expect(s.text).toBe("Final validated answer.");
    expect(s.final).toEqual(final);
  });

  it("marks done and keeps metadata", () => {
    const s = run([
      { type: "answer", ...final },
      {
        type: "done",
        trace_id: "t",
        provider: "p",
        model: "m",
        latency_ms: 12,
        usage: { input_tokens: 1, output_tokens: 2 },
        turns: 2,
      },
    ]);
    expect(s.status).toBe("done");
    expect(s.meta?.trace_id).toBe("t");
  });

  it("pairs tool results with their calls", () => {
    const s = run([
      { type: "tool_call", id: "a", name: "search", input: { query: "sla" } },
      {
        type: "tool_result",
        id: "a",
        name: "search",
        is_error: false,
        summary: "1 hit",
        hits: [{ chunk_id: "c", doc_id: "d", section: "s", title: "T", score: 0.9, snippet: "..." }],
      },
    ]);
    expect(s.tools).toHaveLength(1);
    expect(s.tools[0]).toMatchObject({ status: "done", summary: "1 hit", input: { query: "sla" } });
    expect(s.tools[0]?.hits).toHaveLength(1);
  });

  it("records an error event", () => {
    const s = run([{ type: "answer_delta", text: "part" }, { type: "error", message: "boom" }]);
    expect(s.status).toBe("error");
    expect(s.error).toBe("boom");
    expect(s.text).toBe("part");
  });

  it("flags a stream that ends without an answer, and supports stop", () => {
    const started = chatReducer(initialChatState, { type: "start", question: "q" });
    expect(chatReducer(started, { type: "end" })).toMatchObject({ status: "error" });
    expect(chatReducer(started, { type: "stop" }).status).toBe("stopped");
    const answered = run([{ type: "answer", ...final }], started);
    expect(chatReducer(answered, { type: "end" }).status).toBe("done");
  });
});
