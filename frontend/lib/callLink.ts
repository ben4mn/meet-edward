// The chat work rail's "See the call" link. The `call` tool's result starts with
// a line `call #<id>`; when it does, the receipt opens that call, else the Calls
// list. No imports: it rides /chat's bundle.

const LINE = /^\s*call #([A-Za-z0-9-]{1,64})\s*$/;

/** The call's id from the tool result's first line; null when absent. */
export function callIdFromResult(result: string | null | undefined): string | null {
  if (typeof result !== "string") return null;
  const m = LINE.exec(result.split("\n", 1)[0] ?? "");
  return m ? m[1] : null;
}

/** `/settings/calls?call=<id>`, or the list when the result names no call. */
export function callLinkFromResult(result: string | null | undefined): string {
  const id = callIdFromResult(result);
  return id ? `/settings/calls?call=${encodeURIComponent(id)}` : "/settings/calls";
}
