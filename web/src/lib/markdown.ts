/** Tiny markdown parser: headings, paragraphs, lists, tables, fenced code. */

export type Inline =
  | { kind: "text"; text: string }
  | { kind: "code"; text: string }
  | { kind: "bold"; children: Inline[] };

export type Block =
  | { kind: "heading"; level: number; id: string; inlines: Inline[] }
  | { kind: "paragraph"; inlines: Inline[] }
  | { kind: "list"; ordered: boolean; items: Inline[][] }
  | { kind: "table"; header: Inline[][]; rows: Inline[][][] }
  | { kind: "code"; text: string };

/** Equivalent of Python `re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")`. */
export function slugify(heading: string): string {
  return heading
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function parseInline(text: string): Inline[] {
  const out: Inline[] = [];
  let rest = text;
  while (rest.length > 0) {
    const code = rest.match(/`([^`]+)`/);
    const bold = rest.match(/\*\*(.+?)\*\*/);
    const next = [code, bold]
      .filter((m): m is RegExpMatchArray => m !== null)
      .sort((a, b) => (a.index ?? 0) - (b.index ?? 0))[0];
    if (!next || next.index === undefined) {
      out.push({ kind: "text", text: rest });
      break;
    }
    if (next.index > 0) out.push({ kind: "text", text: rest.slice(0, next.index) });
    const inner = next[1] ?? "";
    out.push(next === code ? { kind: "code", text: inner } : { kind: "bold", children: parseInline(inner) });
    rest = rest.slice(next.index + next[0].length);
  }
  return out;
}

function splitRow(line: string): string[] {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split("|").map((c) => c.trim());
}

const isTableSeparator = (line: string) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line);
const isTableRow = (line: string) => line.includes("|");
const listMatch = (line: string) => line.match(/^\s*(?:([-*+])|(\d+)[.)])\s+(.*)$/);

export function parseMarkdown(md: string): Block[] {
  const lines = md.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    if (line.trim() === "") {
      i++;
      continue;
    }

    const fence = line.match(/^\s*```/);
    if (fence) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i] ?? "")) body.push(lines[i++] ?? "");
      i++; // closing fence
      blocks.push({ kind: "code", text: body.join("\n") });
      continue;
    }

    const heading = line.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/);
    if (heading) {
      const text = heading[2] ?? "";
      blocks.push({
        kind: "heading",
        level: (heading[1] ?? "#").length,
        id: slugify(text),
        inlines: parseInline(text),
      });
      i++;
      continue;
    }

    if (isTableRow(line) && i + 1 < lines.length && isTableSeparator(lines[i + 1] ?? "")) {
      const header = splitRow(line).map(parseInline);
      i += 2;
      const rows: Inline[][][] = [];
      while (i < lines.length && (lines[i] ?? "").trim() !== "" && isTableRow(lines[i] ?? "")) {
        rows.push(splitRow(lines[i] ?? "").map(parseInline));
        i++;
      }
      blocks.push({ kind: "table", header, rows });
      continue;
    }

    const first = listMatch(line);
    if (first) {
      const ordered = first[2] !== undefined;
      const items: Inline[][] = [];
      while (i < lines.length) {
        const m = listMatch(lines[i] ?? "");
        if (m) {
          items.push(parseInline(m[3] ?? ""));
          i++;
        } else if (/^\s{2,}\S/.test(lines[i] ?? "") && items.length > 0) {
          // continuation line of the previous item
          const prev = items.pop() ?? [];
          items.push([...prev, ...parseInline(" " + (lines[i] ?? "").trim())]);
          i++;
        } else break;
      }
      blocks.push({ kind: "list", ordered, items });
      continue;
    }

    const para: string[] = [];
    while (i < lines.length) {
      const l = lines[i] ?? "";
      if (
        l.trim() === "" ||
        /^(#{1,6})\s+/.test(l) ||
        /^\s*```/.test(l) ||
        listMatch(l) ||
        (isTableRow(l) && isTableSeparator(lines[i + 1] ?? ""))
      )
        break;
      para.push(l.trim());
      i++;
    }
    if (para.length === 0) {
      i++; // safety: never loop forever
      continue;
    }
    blocks.push({ kind: "paragraph", inlines: parseInline(para.join(" ")) });
  }
  return blocks;
}
