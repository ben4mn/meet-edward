import Link from "next/link";
import type { BlogPostMeta } from "@/lib/blog";
import { Stars } from "../Sky";

export const day = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });

export function BlogIndexContent({ posts }: { posts: BlogPostMeta[] }) {
  return (
    <ul className="posts">
      {posts.map(({ slug, title, description, publishDate, readingTime, cover }) => (
        <li key={slug}>
          <Link href={`/blog/${slug}`}>
            <div className={`cover sky ${cover.night ? "is-night" : ""}`}>
              {cover.night && <Stars />}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={`/edward/as-${cover.look}.webp`} alt="" width={504} height={480} loading="lazy" />
            </div>
            <h2>{title}</h2>
            <p>{description}</p>
            <small>{day(publishDate)}, {readingTime}</small>
          </Link>
        </li>
      ))}
    </ul>
  );
}
