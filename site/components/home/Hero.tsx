"use client";

import { useEffect, useRef, useState } from "react";
import ready from "@/lib/clay/shapes.json";
import { Clouds } from "../Sky";
import { Edward } from "./Edward";

const GITHUB_URL = "https://github.com/ben4mn/meet-edward";
type Act = { at: number; move?: string; face?: string | null; duck?: boolean; says?: string | null };

// What a tap gets you. The third one is a cold.
const TAPS: Act[][] = [
  [{ at: 0, move: "wiggle", face: "laugh", says: "That tickles." }, { at: 2200, face: null, says: null }],
  [{ at: 0, move: "nod", face: "skeptical", says: "Careful. I bruise." }, { at: 2400, face: null, says: null }],
  [
    { at: 0, face: "wince", says: "Ah…" },
    { at: 1000, face: "surprised", says: "Ahh…" },
    { at: 1900, duck: true, says: "CHOO" },
    { at: 3200, face: "amazed", says: "…oh." },
    { at: 5400, duck: false, face: "shy", says: "Bless me." },
    { at: 7800, face: null, says: null },
  ],
];

export function Hero() {
  const [act, setAct] = useState<{ move: { name: string; n: number } | null; face: string | null; duck: boolean; says: string | null }>({ move: null, face: null, duck: false, says: null });
  const timers = useRef<number[]>([]);
  const taps = useRef(0);

  const run = (acts: Act[]) => {
    timers.current.forEach(clearTimeout);
    timers.current = acts.map(({ at, move, ...rest }) =>
      window.setTimeout(() => setAct((was) => ({ ...was, ...rest, move: move ? { name: move, n: Date.now() } : was.move })), at),
    );
  };

  useEffect(() => {
    run([{ at: 1500, move: "wave", says: "Oh. Hi." }, { at: 4600, says: null }]);
    return () => timers.current.forEach(clearTimeout);
  }, []);

  return (
    <header className="hero sky">
      <Clouds />
      <div className="hero-name">
        <div className="hero-edward">
          <Edward sit still="sit" move={act.move} face={act.face} shape={act.duck ? (ready.duck as Record<string, unknown>) : null} label="Edward, a small round robot, sitting on his own name" />
          <button type="button" aria-label="Poke Edward" onClick={() => run(TAPS[taps.current++ % TAPS.length])} />
          {act.says && <p className="bubble him" key={act.says} aria-live="polite">{act.says}</p>}
        </div>
        <h1>Edward</h1>
      </div>
      <p>An experiment in what happens when you give an AI tools instead of rules. He lives on your Mac and remembers what you tell him.</p>
      <div className="go">
        <a className="button" href={GITHUB_URL}>Get him on GitHub</a>
        <a className="button quiet" href="#film">Watch the film</a>
      </div>
      <small>Free. Open source. Mostly well behaved.</small>
    </header>
  );
}
