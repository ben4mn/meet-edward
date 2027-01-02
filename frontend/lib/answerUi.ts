// An answer that is an interface: a ```ui block in what Edward writes is drawn
// live, in a sandboxed frame, instead of shown as code. Pure: which blocks are
// whole, the answer without them, and what a frame may ask of the app. The
// frame's page is public/edward-ui.html; the component is
// components/chat/AnswerUi.tsx.

/** The fence's language. */
export const UI_LANG = "ui";
/** Sent with each message the owner sends from a client that draws the blocks
 *  (backend services/answer_ui.py): Edward is told he can only then. */
export const DRAWS_HEADER = "X-Edward-Draws";
export const UI_PAGE = "/edward-ui.html";

export const MIN_HEIGHT = 24;
/** Past this it scrolls inside: a runaway layout can't push the chat away. */
export const MAX_HEIGHT = 2400;
export const MAX_SEND_CHARS = 2000;

interface MdNode {
  type: string;
  lang?: string | null;
  position?: { start: { offset?: number }; end: { offset?: number } };
  data?: Record<string, unknown>;
  children?: MdNode[];
}

const CLOSED = /\n[ \t>]*(`{3,}|~{3,})[ \t]*$/;

/** A remark plugin: marks each ui block whose fence has closed. One still
 *  being written, or cut off, is drawn but never run. */
export function remarkUiBlocks() {
  return (tree: MdNode, file: { toString(): string }) => {
    const text = String(file);
    const walk = (node: MdNode) => {
      if (node.type === "code" && node.lang === UI_LANG) {
        const raw = text.slice(node.position?.start.offset ?? 0, node.position?.end.offset ?? 0);
        node.data = { ...node.data, hProperties: { "data-closed": CLOSED.test(raw) ? "yes" : "no" } };
      }
      node.children?.forEach(walk);
    };
    walk(tree);
  };
}

/** The answer's words, without its interfaces (Copy). An answer that is only
 *  an interface keeps its source. */
export function withoutUi(markdown: string): string {
  const words = (markdown || "")
    .replace(/^[ \t]*(`{3,}|~{3,})ui[ \t]*\n[\s\S]*?(?:^[ \t]*\1[ \t]*$|$(?![\s\S]))/gm, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return words || markdown;
}

export type UiMessage =
  | { type: "ready" }
  | { type: "height"; h: number }
  | { type: "send"; text: string }
  | { type: "open"; url: string }
  | { type: "error"; message: string }
  | { type: "scroll" };

/** What a frame said, checked: it is a page Edward wrote, not the app. */
export function readUiMessage(data: unknown): UiMessage | null {
  if (!data || typeof data !== "object") return null;
  const m = data as Record<string, unknown>;
  switch (m.type) {
    case "ready":
    case "scroll":
      return { type: m.type };
    case "height":
      return typeof m.h === "number" && Number.isFinite(m.h)
        ? { type: "height", h: Math.min(MAX_HEIGHT, Math.max(MIN_HEIGHT, Math.ceil(m.h))) }
        : null;
    case "send": {
      const text = typeof m.text === "string" ? m.text.trim().slice(0, MAX_SEND_CHARS) : "";
      return text ? { type: "send", text } : null;
    }
    case "open":
      return typeof m.url === "string" && m.url ? { type: "open", url: m.url } : null;
    case "error":
      return typeof m.message === "string" ? { type: "error", message: m.message.slice(0, 300) } : null;
    default:
      return null;
  }
}
