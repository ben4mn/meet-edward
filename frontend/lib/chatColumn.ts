// The chat's one reading column. The desktop
// header's title, source and age, the transcript and the composer's box share
// it, so the page reads as one column beside the sidebar. Only tables and code
// break out wider.
export const READING_COLUMN = "mx-auto w-full max-w-3xl px-4 md:px-6";

/**
 * Soft edges where the transcript slides under the header and the
 * composer: a 16 px fade at the top and 24 px at the bottom, never a hard
 * line through half a heading. The column's own padding (pt-5, pb-8) keeps
 * the first and last lines clear of the fade at rest.
 */
export const EDGE_FADE =
  "[mask-image:linear-gradient(to_bottom,transparent,#000_16px,#000_calc(100%-24px),transparent)]";
