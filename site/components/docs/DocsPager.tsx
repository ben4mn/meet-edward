import Link from "next/link";
import { DOCS_PAGES } from "../../lib/docsNav";

export function DocsPager({ slug }: { slug: string }) {
  const i = DOCS_PAGES.findIndex((p) => p.slug === slug);
  const before = DOCS_PAGES[i - 1];
  const after = DOCS_PAGES[i + 1];
  return (
    <nav className="pager" aria-label="Previous and next page">
      {[["Before this", before], ["Next", after]].map(([word, page]) =>
        typeof page === "object" ? (
          <Link key={page.slug} href={`/docs/${page.slug}`} data-next={page === after || undefined}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={`/edward/as-${page.slug}.webp`} alt="" width={504} height={480} loading="lazy" />
            <span><small>{word as string}</small>{page.label}</span>
          </Link>
        ) : null,
      )}
    </nav>
  );
}
