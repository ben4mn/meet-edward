"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Edward } from "./Edward";

const GITHUB_URL = "https://github.com/ben4mn/meet-edward";

export function Hero() {
  const [move, setMove] = useState<{ name: string; n: number } | null>(null);

  // One hello, a moment after he arrives.
  useEffect(() => {
    const t = setTimeout(() => setMove({ name: "wave", n: 1 }), 1600);
    return () => clearTimeout(t);
  }, []);

  return (
    <header className="hero">
      <div className="hero-words">
        <h1>An assistant with a mind of his own.</h1>
        <p>
          Edward remembers what you tell him and keeps the promises he makes.
          How he looks, how he behaves and what he changes next are up to him.
        </p>
        <div className="hero-go">
          <a className="button" href={GITHUB_URL}>Get Edward on GitHub</a>
          <Link className="button quiet" href="#day">See a day with him</Link>
        </div>
        <small>Free and open source. Runs on your own Mac.</small>
      </div>
      <Edward className="hero-edward" still="idle" move={move} label="Edward, a small round clay robot with a big dark visor, waving" />
    </header>
  );
}
