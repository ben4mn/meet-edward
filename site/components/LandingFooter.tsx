import Link from "next/link";

export function LandingFooter() {
  return (
    <footer className="site-foot">
      <p>Edward is open source under Apache 2.0.</p>
      <p>
        Made by <a href="https://zyroi.com">Ben Foreman</a>
      </p>
      <div>
        <Link href="/docs">Docs</Link>
        <Link href="/blog">Blog</Link>
        <a href="https://github.com/ben4mn/meet-edward">GitHub</a>
        <a href="https://linkedin.com/in/ben4mn">LinkedIn</a>
      </div>
    </footer>
  );
}
