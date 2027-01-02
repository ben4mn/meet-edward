import type { Metadata } from "next";
import { LandingNav } from "@/components/LandingNav";
import { LandingFooter } from "@/components/LandingFooter";
import { PageTop } from "@/components/PageTop";
import { BlogIndexContent } from "@/components/blog/BlogIndexContent";
import { getPublishedPosts } from "@/lib/blog";

export const metadata: Metadata = {
  title: "Blog — Edward",
  description:
    "Notes on building Edward, an open-source AI assistant that remembers, follows through and runs on your Mac.",
  alternates: { canonical: "/blog" },
  openGraph: {
    title: "Blog — Edward",
    description:
      "Notes on building Edward, an open-source AI assistant that remembers, follows through and runs on your Mac.",
    url: "/blog",
  },
};

export default function BlogPage() {
  const posts = getPublishedPosts().map(
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    ({ content, editorsNote, ...meta }) => meta
  );

  return (
    <div className="home reading">
      <LandingNav />
      <main className="blog">
        <PageTop still="teapot" says="Sit down. I’ll tell you about it.">
          <h1>Blog</h1>
          <p className="subtitle">Notes on building an assistant who remembers, follows through and sometimes turns into a teapot.</p>
        </PageTop>
        <BlogIndexContent posts={posts} />
      </main>
      <LandingFooter />
    </div>
  );
}
