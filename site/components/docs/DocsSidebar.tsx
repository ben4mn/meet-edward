"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { DOCS_PAGES, DOCS_SECTIONS } from "../../lib/docsNav";

/** The docs' pages: a column on a wide screen, a menu on a phone. */
export function DocsSidebar() {
  const slug = usePathname().replace(/^\/docs\/?/, "").replace(/\/$/, "");
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (menu.current) menu.current.open = false;
  }, [slug]);

  const list = DOCS_SECTIONS.map((section) => (
    <div key={section}>
      <h2>{section}</h2>
      <ul>
        {DOCS_PAGES.filter((p) => p.section === section).map((p) => (
          <li key={p.slug}>
            <Link href={`/docs/${p.slug}`} aria-current={p.slug === slug ? "page" : undefined}>{p.label}</Link>
          </li>
        ))}
      </ul>
    </div>
  ));
  return (
    <>
      <nav className="docs-nav" aria-label="Docs">{list}</nav>
      <details className="docs-menu" ref={menu}>
        <summary>{DOCS_PAGES.find((p) => p.slug === slug)?.label ?? "Docs"}</summary>
        <nav aria-label="Docs">{list}</nav>
      </details>
    </>
  );
}
