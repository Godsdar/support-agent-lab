/**
 * Incremental Server-Sent Events parser.
 *
 * Feed it decoded text chunks as they arrive; it returns the events completed
 * by that chunk. Handles LF, CRLF and bare CR line endings (also when a CRLF
 * pair is split across chunks), multi-line `data:` fields, comment lines
 * (`: ping`) and frames split at arbitrary points. A trailing partial frame is
 * kept in the buffer and never emitted early.
 */
export interface SseEvent {
  event: string;
  data: string;
  id?: string;
}

export class SseParser {
  private buffer = "";
  private eventName = "";
  private dataLines: string[] = [];
  private lastId: string | undefined;

  feed(chunk: string): SseEvent[] {
    this.buffer += chunk;
    const out: SseEvent[] = [];
    const buf = this.buffer;
    let start = 0;
    let i = 0;
    while (i < buf.length) {
      const c = buf[i];
      if (c !== "\n" && c !== "\r") {
        i++;
        continue;
      }
      // A trailing CR may be the first half of CRLF: wait for the next chunk.
      if (c === "\r" && i === buf.length - 1) break;
      const line = buf.slice(start, i);
      i += c === "\r" && buf[i + 1] === "\n" ? 2 : 1;
      start = i;
      const ev = this.processLine(line);
      if (ev) out.push(ev);
    }
    this.buffer = buf.slice(start);
    return out;
  }

  private processLine(line: string): SseEvent | null {
    if (line === "") return this.dispatch();
    if (line.startsWith(":")) return null; // comment / keep-alive
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    switch (field) {
      case "event":
        this.eventName = value;
        break;
      case "data":
        this.dataLines.push(value);
        break;
      case "id":
        if (!value.includes("\0")) this.lastId = value;
        break;
      default:
        break; // retry and unknown fields are ignored
    }
    return null;
  }

  private dispatch(): SseEvent | null {
    const hasData = this.dataLines.length > 0;
    const ev: SseEvent | null = hasData
      ? {
          event: this.eventName || "message",
          data: this.dataLines.join("\n"),
          ...(this.lastId !== undefined ? { id: this.lastId } : {}),
        }
      : null;
    this.eventName = "";
    this.dataLines = [];
    return ev;
  }
}

/** Convenience for one-shot parsing of a complete text. */
export function parseSse(text: string): SseEvent[] {
  return new SseParser().feed(text);
}
