import type { ChatEvent, DoneMeta, FinalAnswer, Hit } from "./types";

export interface ToolStep {
  id: string;
  name: string;
  input: unknown;
  status: "running" | "done" | "error";
  summary?: string;
  hits?: Hit[];
}

export type ChatStatus = "idle" | "streaming" | "done" | "error" | "stopped";

export interface ChatState {
  status: ChatStatus;
  question: string;
  tools: ToolStep[];
  /** Visible answer text: streamed deltas, replaced by the final answer. */
  text: string;
  final: FinalAnswer | null;
  meta: DoneMeta | null;
  error: string | null;
}

export type ChatAction =
  | { type: "start"; question: string }
  | { type: "event"; event: ChatEvent }
  | { type: "stop" }
  | { type: "fail"; message: string }
  | { type: "end" };

export const initialChatState: ChatState = {
  status: "idle",
  question: "",
  tools: [],
  text: "",
  final: null,
  meta: null,
  error: null,
};

function applyEvent(state: ChatState, event: ChatEvent): ChatState {
  switch (event.type) {
    case "tool_call": {
      const step: ToolStep = {
        id: event.id,
        name: event.name,
        input: event.input,
        status: "running",
      };
      const exists = state.tools.some((t) => t.id === event.id);
      return {
        ...state,
        tools: exists
          ? state.tools.map((t) => (t.id === event.id ? { ...t, ...step } : t))
          : [...state.tools, step],
      };
    }
    case "tool_result": {
      const patch: Partial<ToolStep> = {
        status: event.is_error ? "error" : "done",
        summary: event.summary,
        ...(event.hits ? { hits: event.hits } : {}),
      };
      const found = state.tools.some((t) => t.id === event.id);
      return {
        ...state,
        tools: found
          ? state.tools.map((t) => (t.id === event.id ? { ...t, ...patch } : t))
          : [
              ...state.tools,
              { id: event.id, name: event.name, input: undefined, status: "done", ...patch },
            ],
      };
    }
    case "answer_delta":
      return { ...state, text: state.text + event.text };
    case "answer_reset":
      return { ...state, text: "" };
    case "answer": {
      const { type: _type, ...final } = event;
      return { ...state, final, text: final.answer };
    }
    case "done": {
      const { type: _type, ...meta } = event;
      return { ...state, meta, status: state.status === "error" ? "error" : "done" };
    }
    case "error":
      return { ...state, status: "error", error: event.message };
  }
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "start":
      return { ...initialChatState, status: "streaming", question: action.question };
    case "event":
      return applyEvent(state, action.event);
    case "stop":
      return state.status === "streaming" ? { ...state, status: "stopped" } : state;
    case "fail":
      return { ...state, status: "error", error: action.message };
    case "end":
      // The stream closed: anything still "streaming" ended without a `done` event.
      if (state.status !== "streaming") return state;
      return state.final
        ? { ...state, status: "done" }
        : { ...state, status: "error", error: "The stream ended before an answer arrived." };
  }
}
