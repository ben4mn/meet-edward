import { Children, isValidElement, type ReactNode } from "react";
import { DocsPager } from "./DocsPager";
import { PageTop } from "../PageTop";

/** A docs page: its h1 and subtitle go up into the sky with him, the rest reads below. */
export function DocsContent({ slug, children }: { slug: string; children: ReactNode }) {
  const parts = Children.toArray(children);
  const top = (node: ReactNode) => isValidElement<{ className?: string }>(node) && (node.type === "h1" || node.props.className === "subtitle");
  return (
    <>
      <article>
        <PageTop slug={slug}>{parts.filter(top)}</PageTop>
        <div className="docs-prose">{parts.filter((p) => !top(p))}</div>
      </article>
      <DocsPager slug={slug} />
    </>
  );
}
