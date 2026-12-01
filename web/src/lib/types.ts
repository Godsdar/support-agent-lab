export type Role = "user" | "admin";
export interface User {
  email: string;
  role: Role;
}

export type Mode = "hybrid" | "vector" | "keyword";
export type Store = "pgvector" | "qdrant";
export type Confidence = "low" | "medium" | "high";

export interface Hit {
  chunk_id: string;
  doc_id: string;
  section: string;
  title: string;
  score: number;
  snippet: string;
}

export interface Citation {
  chunk_id: string;
  doc_id: string;
  section: string;
  quote: string;
}

export interface FinalAnswer {
  answer: string;
  answerable: boolean;
  confidence: Confidence;
  citations: Citation[];
  follow_up_questions: string[];
}

export interface DoneMeta {
  trace_id: string;
  provider: string;
  model: string;
  latency_ms: number;
  usage: { input_tokens: number; output_tokens: number };
  turns: number;
}

export type ChatEvent =
  | { type: "tool_call"; id: string; name: string; input: unknown }
  | {
      type: "tool_result";
      id: string;
      name: string;
      is_error: boolean;
      summary: string;
      hits: Hit[] | null;
    }
  | { type: "answer_delta"; text: string }
  | { type: "answer_reset" }
  | ({ type: "answer" } & FinalAnswer)
  | ({ type: "done" } & DoneMeta)
  | { type: "error"; message: string };

export interface DocSummary {
  doc_id: string;
  title: string;
  category: string;
  sections: { anchor: string; heading: string }[];
}

export interface DocDetail {
  doc_id: string;
  title: string;
  category: string;
  markdown: string;
}
