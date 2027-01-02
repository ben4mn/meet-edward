// Rows that fit whole (B13, 2026-12-20). A card on the stage clips what runs
// past its edge, and a clipped row reads as a fault — the eight-piece shot
// cut "Parker lands: flight 120" in half. A row that does not fit whole is not
// drawn: one fewer row, never a cut line.

/** How many leading rows end inside `limit` (each row's bottom measured from the box's top). */
export function rowsThatFit(bottoms: readonly number[], limit: number): number {
  if (!(limit > 0)) return bottoms.length; // not laid out (tests, a hidden tab): draw them all
  let n = 0;
  for (const bottom of bottoms) {
    if (bottom > limit + 1) break;
    n++;
  }
  return n;
}

/**
 * Mark the rows of `box` (its children matching `selector`) that do not fit
 * whole with `data-fit-cut="true"` (the stylesheet hides them). The box's
 * visible height is its client height less its bottom padding.
 */
export function fitRows(box: HTMLElement, selector: string): void {
  const rows = Array.from(box.querySelectorAll<HTMLElement>(selector));
  for (const row of rows) row.removeAttribute("data-fit-cut");
  if (!rows.length) return;
  const top = box.getBoundingClientRect().top;
  const pad = parseFloat(getComputedStyle(box).paddingBottom) || 0;
  const limit = box.clientHeight - pad;
  const keep = rowsThatFit(
    rows.map((r) => r.getBoundingClientRect().bottom - top),
    limit,
  );
  for (const row of rows.slice(keep)) row.setAttribute("data-fit-cut", "true");
}
