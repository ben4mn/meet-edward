import Link from "next/link";
import { EdwardAvatar } from "./EdwardAvatar";

export function LandingNav() {
  return (
    <nav className="site-nav" aria-label="Main">
      <Link href="/" className="site-name">
        <EdwardAvatar size={34} />
        Edward
      </Link>
      <div>
        <Link href="/#day" className="wide">His day</Link>
        <Link href="/#included" className="wide">What you get</Link>
        <Link href="/docs">Docs</Link>
        <Link href="/blog">Blog</Link>
        <a href="https://github.com/ben4mn/meet-edward">GitHub</a>
      </div>
    </nav>
  );
}
