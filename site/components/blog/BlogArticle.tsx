import Link from "next/link";
import { Calendar, Clock, ArrowLeft } from "lucide-react";
import type { BlogPost } from "@/lib/blog";
import { getPublishedPost } from "@/lib/blog";

function formatDate(dateStr: string): string {
  return new Date(dateStr + "T00:00:00").toLocaleDateString("en-US", {
    month: "long",
    day: "numeric",
    year: "numeric",
  });
}

export function BlogArticle({ post }: { post: BlogPost }) {
  return (
    <article className="max-w-3xl mx-auto px-6 py-12 lg:py-16">
      <Link
        href="/blog"
        className="inline-flex items-center gap-1.5 text-sm text-[#0b5f86] hover:text-[#0f2a3a] transition-colors mb-8"
      >
        <ArrowLeft className="w-4 h-4" />
        All posts
      </Link>
      <header className="mb-10">
        <h1 className="font-semibold tracking-[-0.03em] text-3xl sm:text-4xl text-[#0f2a3a] mb-4 leading-tight">
          {post.title}
        </h1>
        <div className="flex flex-wrap items-center gap-4 text-sm text-[#56707e]">
          <span className="flex items-center gap-1.5">
            <Calendar className="w-4 h-4" />
            {formatDate(post.publishDate)}
          </span>
          <span className="flex items-center gap-1.5">
            <Clock className="w-4 h-4" />
            {post.readingTime}
          </span>
        </div>
      </header>
      <div className="docs-prose">
        {post.editorsNote && <div className="note">{post.editorsNote()}</div>}
        {post.content()}
      </div>
      {post.relatedSlugs && post.relatedSlugs.length > 0 && (
        <div className="mt-16 pt-8 border-t border-[#0f2a3a]/15">
          <h3 className="text-lg font-semibold text-[#0f2a3a] mb-4">Related Posts</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            {post.relatedSlugs.map(slug => {
              const related = getPublishedPost(slug);
              if (!related) return null;
              return (
                <a
                  key={slug}
                  href={`/blog/${slug}`}
                  className="block p-4 rounded-lg border border-[#0f2a3a]/15 hover:border-[#0f2a3a]/30 hover:bg-[#0f2a3a]/5 transition-colors"
                >
                  <div className="font-medium text-[#0f2a3a] mb-1">{related.title}</div>
                  <div className="text-sm text-[#56707e]">{related.readingTime} read</div>
                </a>
              );
            })}
          </div>
        </div>
      )}
    </article>
  );
}
