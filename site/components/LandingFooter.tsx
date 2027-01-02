import Link from "next/link";
import { Stars } from "./Sky";

/** Every page ends at bedtime. */
export function LandingFooter() {
  return (
    <footer className="site-foot">
      <Stars />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/edward/as-moon.webp" alt="Edward as a white cat asleep on a yellow moon" width={504} height={480} loading="lazy" />
      <p className="goodnight">Go to bed.</p>
      <div>
        <Link href="/a-day">A day with him</Link>
        <Link href="/docs/introduction">Docs</Link>
        <Link href="/blog">Blog</Link>
        <a href="https://github.com/ben4mn/meet-edward">GitHub</a>
        <a href="https://linkedin.com/in/ben4mn">LinkedIn</a>
      </div>
      <p>
        Open source under Apache 2.0. Made by <a href="https://zyroi.com">Ben Foreman</a>.
      </p>
    </footer>
  );
}
