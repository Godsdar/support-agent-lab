import { describe, expect, it } from "vitest";
import { SseParser } from "./sse";

describe("SseParser", () => {
  it("parses LF-terminated frames", () => {
    const p = new SseParser();
    const out = p.feed('event: answer_delta\ndata: {"text":"Hi"}\n\nevent: done\ndata: {}\n\n');
    expect(out).toEqual([
      { event: "answer_delta", data: '{"text":"Hi"}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("parses CRLF-terminated frames (sse-starlette)", () => {
    const p = new SseParser();
    const out = p.feed('event: tool_call\r\ndata: {"id":"1"}\r\n\r\nevent: done\r\ndata: {}\r\n\r\n');
    expect(out.map((e) => e.event)).toEqual(["tool_call", "done"]);
    expect(out[0]?.data).toBe('{"id":"1"}');
  });

  it("joins multi-line data with newlines", () => {
    const p = new SseParser();
    const out = p.feed("event: x\ndata: line one\ndata: line two\ndata:\ndata: last\n\n");
    expect(out).toEqual([{ event: "x", data: "line one\nline two\n\nlast" }]);
  });

  it("ignores comment pings and defaults the event name to message", () => {
    const p = new SseParser();
    const out = p.feed(": ping\r\n\r\n: ping\n\ndata: hello\n\n");
    expect(out).toEqual([{ event: "message", data: "hello" }]);
  });

  it("reassembles a frame split across three chunks", () => {
    const p = new SseParser();
    expect(p.feed("event: answer_de")).toEqual([]);
    expect(p.feed('lta\r\ndata: {"text":"par')).toEqual([]);
    expect(p.feed('tial"}\r\n\r\n')).toEqual([
      { event: "answer_delta", data: '{"text":"partial"}' },
    ]);
  });

  it("handles CRLF split between chunks", () => {
    const p = new SseParser();
    expect(p.feed("event: a\r")).toEqual([]);
    expect(p.feed("\ndata: 1\r")).toEqual([]);
    expect(p.feed("\n\r")).toEqual([]);
    expect(p.feed("\n")).toEqual([{ event: "a", data: "1" }]);
  });

  it("does not emit a trailing partial frame early", () => {
    const p = new SseParser();
    expect(p.feed("event: a\ndata: 1\n\nevent: b\ndata: 2\n")).toEqual([{ event: "a", data: "1" }]);
    // Complete line but no blank line yet: still not emitted.
    expect(p.feed("data: more")).toEqual([]);
    expect(p.feed("\n\n")).toEqual([{ event: "b", data: "2\nmore" }]);
  });

  it("strips only a single leading space from values", () => {
    const p = new SseParser();
    expect(p.feed("data:  two spaces\n\n")).toEqual([{ event: "message", data: " two spaces" }]);
    expect(p.feed("data:nospace\n\n")).toEqual([{ event: "message", data: "nospace" }]);
  });
});
