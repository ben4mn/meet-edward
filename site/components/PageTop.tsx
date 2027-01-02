import type { ReactNode } from "react";
import { DOCS_PAGES } from "../lib/docsNav";
import { Clouds, Stars } from "./Sky";

/** The top of a reading page: a piece of his sky, the title, and him dressed for the subject with something to say. */
export function PageTop({ slug, still = slug, says = DOCS_PAGES.find((p) => p.slug === slug)?.says, night, children }: { slug?: string; still?: string; says?: string; night?: boolean; children: ReactNode }) {
  return (
    <header className={`page-top sky ${night ? "is-night" : ""}`}>
      {night ? <Stars /> : <Clouds />}
      <div>{children}</div>
      <figure aria-hidden="true">
        {says && <p className="bubble him">{says}</p>}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={`/edward/as-${still}.webp`} alt="" width={504} height={480} />
      </figure>
    </header>
  );
}
