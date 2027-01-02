import Link from "next/link";
import { EdwardAvatar } from "./EdwardAvatar";

export function LandingNav() {
  return (
    <nav className="site-nav" aria-label="Main">
      <Link href="/" className="site-name" aria-label="Edward, home">
        <EdwardAvatar size={36} />
        <span>Edward</span>
      </Link>
      <div>
        <Link href="/a-day">A day with him</Link>
        <Link href="/docs/introduction">Docs</Link>
        <Link href="/blog">Blog</Link>
        <a href="https://github.com/ben4mn/meet-edward">GitHub</a>
      </div>
    </nav>
  );
}
