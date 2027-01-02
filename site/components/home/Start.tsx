"use client";

// He climbs out of the terminal, as in the clip: the script runs, the window fills, and he is sitting on it.

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Clouds } from "../Sky";
import { Edward } from "./Edward";

const TYPED = "git clone https://github.com/ben4mn/meet-edward.git\ncd meet-edward && ./setup.sh";
const OUT = ["==> Checking this Mac", "    ok  macOS on arm64", "==> Database edward", "    ok  extension vector in edward", "==> Settings (.env)", "    ok  created .env from .env.example", "", "=== Edward is set up ==="];

export function Start() {
  const root = useRef<HTMLElement>(null);
  const [n, setN] = useState(TYPED.length);
  const [lines, setLines] = useState(OUT.length);
  const [here, setHere] = useState(true);
  const [move, setMove] = useState<{ name: string; n: number } | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const el = root.current;
    if (!el || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timers: number[] = [];
    const later = (ms: number, f: () => void) => timers.push(window.setTimeout(f, ms));
    setN(0);
    setLines(0);
    setHere(false);
    const io = new IntersectionObserver(([e]) => {
      if (!e.isIntersecting) return;
      io.disconnect();
      for (let i = 1; i <= TYPED.length; i++) later(300 + i * 26, () => setN(i));
      const done = 700 + TYPED.length * 26;
      OUT.forEach((_, i) => later(done + i * 210, () => setLines(i + 1)));
      later(done + OUT.length * 210 + 300, () => setHere(true));
      later(done + OUT.length * 210 + 1500, () => setMove({ name: "wave", n: 1 }));
    }, { threshold: 0.45 });
    io.observe(el);
    return () => {
      io.disconnect();
      timers.forEach(clearTimeout);
    };
  }, []);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(TYPED);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // No clipboard here: the text can still be selected.
    }
  };

  const typed = TYPED.slice(0, n).split("\n");
  return (
    <section className="start sky" id="get-started" ref={root}>
      <Clouds />
      <h2>{here ? "He’s yours." : "Want your own Edward?"}</h2>
      <div className="terminal" data-here={here || undefined}>
        <div className="terminal-edward"><Edward sit still="sit" move={move} /></div>
        <div className="window">
          <header><i /><i /><i /><button type="button" onClick={copy}>{copied ? "Copied" : "Copy"}</button></header>
          <pre aria-label={TYPED}>
            {typed.map((l, i) => <span key={i}><em>$</em> {l}{"\n"}</span>)}
            {OUT.slice(0, lines).map((l, i) => <span key={`o${i}`}>{l.startsWith("    ok") ? <><em>{"    ok"}</em>{l.slice(6)}</> : l.startsWith("=") ? <b>{l}</b> : l}{"\n"}</span>)}
          </pre>
        </div>
      </div>
      <p>You need a Mac with Apple silicon that stays on, Homebrew and an Anthropic API key. One script does the rest, and Claude Code can walk you through it.</p>
      <div className="go">
        <a className="button" href="https://github.com/ben4mn/meet-edward">Get him on GitHub</a>
        <Link className="button quiet" href="/docs/beginner-guide">Step-by-step guide</Link>
      </div>
    </section>
  );
}
