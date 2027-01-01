import type { Metadata } from "next";
import { LandingNav } from "@/components/LandingNav";
import { LandingFooter } from "@/components/LandingFooter";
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
    <div className="min-h-screen bg-[#f5fafd] text-[#0f2a3a]">
      <LandingNav />
      <main className="pt-24 pb-16 px-6">
        <div className="max-w-4xl mx-auto">
          <h1 className="font-semibold tracking-[-0.03em] text-3xl sm:text-4xl text-[#0f2a3a] mb-3">
            Blog
          </h1>
          <p className="text-[#56707e] text-lg mb-12">
            Notes on building an AI assistant that remembers, follows through
            and runs on your Mac.
          </p>
          <BlogIndexContent posts={posts} />
        </div>
      </main>
      <LandingFooter />
    </div>
  );
}
