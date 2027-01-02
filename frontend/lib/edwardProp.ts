// What Edward holds, and why: props tell the truth about the work, so only
// a tool that is running right now earns one (Edward v2, 2026-10-25). Its
// own module so the presence provider can ask without loading the clay
// contract (lib/edwardBody.ts re-exports it).

export type Prop = "none" | "magnifier" | "wrench" | "clipboard" | "suitcase" | "envelope" | "broom";

export function propForTool(tool: string | null | undefined): Prop {
  switch (tool) {
    case "web_search":
    case "web_fetch":
    case "browser":
    case "chrome":
    case "look":
      return "magnifier";
    case "bash":
    case "str_replace_based_edit_tool":
      return "wrench";
    case "plan":
      return "clipboard";
    case "send_message":
    case "tell_owner":
      return "envelope";
    default:
      return "none";
  }
}

/** What the live Edward holds: the running tool's prop, else a
 *  broom while the 03:00 nightly runs (it is his sleep: decay, dedup, the
 *  profile rewrite — a real tidy). Nothing else. */
export function propFor(tool: string | null | undefined, wakeReason: string | null | undefined): Prop {
  const p = propForTool(tool);
  if (p !== "none") return p;
  return wakeReason === "nightly" ? "broom" : "none";
}
