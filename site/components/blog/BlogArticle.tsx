import Link from "next/link";
import type { BlogPost } from "@/lib/blog";
import { getPublishedPost } from "@/lib/blog";
import { PageTop } from "../PageTop";
import { day } from "./BlogIndexContent";

export function BlogArticle({ post }: { post: BlogPost }) {
  const related = (post.relatedSlugs ?? []).map(getPublishedPost).filter((p): p is BlogPost => Boolean(p));
  return (
    <>
      <article>
      <PageTop still={post.cover.look} says={post.cover.says} night={post.cover.night}>
        <h1>{post.title}</h1>
        <p className="subtitle">{day(post.publishDate)}, {post.readingTime}</p>
      </PageTop>
      <div className="docs-prose">
        {post.editorsNote && <div className="note">{post.editorsNote()}</div>}
        {post.content()}
      </div>
      </article>
      <nav className="pager" aria-label="More posts">
        {related.slice(0, 2).map((r) => (
          <Link key={r.slug} href={`/blog/${r.slug}`}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={`/edward/as-${r.cover.look}.webp`} alt="" width={504} height={480} loading="lazy" />
            <span><small>Read next</small>{r.title}</span>
          </Link>
        ))}
      </nav>
    </>
  );
}
