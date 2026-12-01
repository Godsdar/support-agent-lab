import { describe, expect, it } from "vitest";
import { parseMarkdown, slugify } from "./markdown";

describe("markdown", () => {
  it("slugifies like the backend", () => {
    expect(slugify("SLA Credits & Exclusions")).toBe("sla-credits-exclusions");
    expect(slugify("  --Hello, World!-- ")).toBe("hello-world");
  });

  it("parses headings, lists, tables and inline formatting", () => {
    const blocks = parseMarkdown(
      "# Title\n\n## SLA Credits\n\nSome **bold** and `code`.\n\n- a\n- b\n\n| Tier | Credit |\n|---|---|\n| 99.9 | 10% |\n",
    );
    expect(blocks.map((b) => b.kind)).toEqual(["heading", "heading", "paragraph", "list", "table"]);
    expect(blocks[1]).toMatchObject({ kind: "heading", level: 2, id: "sla-credits" });
    const table = blocks[4];
    expect(table?.kind === "table" && table.rows).toHaveLength(1);
  });
});
