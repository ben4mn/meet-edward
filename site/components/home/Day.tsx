"use client";

// One day with Edward, start to finish. He stands still while the day goes past, and the sky behind him keeps the time.
// Everyone in it is invented.

import { useEffect, useRef, useState, type ReactNode } from "react";
import shapes from "@/lib/clay/shapes.json";
import type { Capability } from "@/lib/capabilities";
import { Edward, type EdwardProps } from "./Edward";
import { Tag } from "./Tag";

interface Moment {
  time: string;
  sky: string;
  title: string;
  words: string;
  of: Capability;
  act: Pick<EdwardProps, "mood" | "prop" | "face" | "shape"> & { move?: string };
  shows: ReactNode;
}

const MOMENTS: Moment[] = [
  {
    time: "7:12 am",
    sky: "dawn",
    title: "You text him like anyone else",
    words: "Write @Edward in any iMessage chat, or open his app and type or talk. It is the same Edward with the same memory, and he can tell you where he heard a thing.",
    of: "pings",
    act: { mood: "idle", face: "listening", move: "nod" },
    shows: (
      <div className="chat">
        <p className="bubble blue">@Edward what was the paint in the hallway?</p>
        <p className="bubble him">Quiet Fern, in satin. There’s half a tin left in the garage.</p>
        <p className="source">You told me on March 3, the day you bought it</p>
      </div>
    ),
  },
  {
    time: "9:40 am",
    sky: "morning",
    title: "He does the work, and shows it",
    words: "He has a computer of his own: a shell, files and a browser. Every step shows while he works, then folds away under his answer.",
    of: "computer",
    act: { mood: "work", prop: "magnifier" },
    shows: (
      <div className="chat">
        <p className="bubble blue">Can you find Biscuit a vet that’s open Saturday?</p>
        <ul className="steps">
          <li>Searched for vets near home</li>
          <li>Read 4 websites</li>
          <li>Checked your Saturday: free until 1 pm</li>
        </ul>
        <p className="bubble him">Two are. Elm Street has 10:20 and takes new dogs. Want me to ask for it?</p>
      </div>
    ),
  },
  {
    time: "1:05 pm",
    sky: "noon",
    title: "Nobody asked him to do this",
    words: "He gets time of his own and decides what to do with it. When he acts on his own, he writes down why, so you can always read his reasons.",
    of: "wakes",
    act: { mood: "think", face: "curious" },
    shows: (
      <div className="journal">
        <h4>The dishwasher</h4>
        <p>You said it was making that noise again. I looked up the model, and the warranty ends Friday. I wrote the claim and left it in your notes, ready to send.</p>
        <footer>From Edward’s journal</footer>
      </div>
    ),
  },
  {
    time: "4:20 pm",
    sky: "afternoon",
    title: "He notices, and says it once",
    words: "If you let him, he reads what comes in and mostly stays quiet. When something really needs you, you hear it one time, with what he already knows about it.",
    of: "noticing",
    act: { mood: "attention", face: "hopeful", move: "perk" },
    shows: (
      <div className="push">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/edward/face.webp" alt="" width={44} height={44} />
        <div>
          <b>Edward</b>
          <p>Parker needs the cabin deposit by 6 tonight. On Tuesday you said you’d cover it.</p>
        </div>
      </div>
    ),
  },
  {
    time: "6:30 pm",
    sky: "evening",
    title: "It’s about to rain, so he’s an umbrella",
    words: "He is made of clay and can turn into whatever he likes. Nothing in the code says rain means umbrella. He thought it was a good way to tell you.",
    of: "body",
    act: { mood: "idle", shape: shapes.umbrella, face: "happy" },
    shows: (
      <div className="chat">
        <p className="bubble him">Rain from seven. Rowan’s coat is still in your car.</p>
      </div>
    ),
  },
  {
    time: "9:15 pm",
    sky: "dusk",
    title: "He fixes what he got wrong",
    words: "He failed to read a scanned letter twice this week, so he wrote that down, built the missing piece, tested it and put it live. Then he told you.",
    of: "evolve",
    act: { mood: "work", prop: "wrench", face: "determined" },
    shows: (
      <div className="journal">
        <h4>I can read scanned letters now</h4>
        <p>I couldn’t on Monday or on Thursday. I built it on a branch, the checks passed, and it has been live since 9:02. If it breaks, I go back to how I was.</p>
        <footer>From Edward’s journal</footer>
      </div>
    ),
  },
  {
    time: "3:00 am",
    sky: "night",
    title: "He sleeps on it",
    words: "While the house is quiet he goes over the day, tidies what he knows and lets old plans go. What you told him yourself, he keeps.",
    of: "night",
    act: { mood: "resting" },
    shows: (
      <ul className="steps night">
        <li>Folded three notes that said the same thing</li>
        <li>Let go of last week’s lunch plan</li>
        <li>Will ask how the vet went, Saturday afternoon</li>
      </ul>
    ),
  },
];

export function Day() {
  const list = useRef<HTMLOListElement>(null);
  const [now, setNow] = useState(0);

  useEffect(() => {
    const items = Array.from(list.current?.children ?? []);
    const phone = window.matchMedia("(max-width: 860px)").matches;
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) if (e.isIntersecting) setNow(items.indexOf(e.target));
      },
      // The line a moment has to cross to be the one that is on: a little above the middle, lower on a phone, where he stands on top.
      { rootMargin: phone ? "-62% 0px -37% 0px" : "-50% 0px -49% 0px" },
    );
    items.forEach((item) => io.observe(item));
    return () => io.disconnect();
  }, []);

  const on = MOMENTS[now];
  return (
    <section className="day" id="day" data-sky={on.sky}>
      <div className="sky" aria-hidden="true" />
      <div className="day-head">
        <h1>One day,<br />start to finish.</h1>
        <p>
          Seven moments with Edward, from the first text to the middle of the night. Each
          one says whether it works right away or you switch it on.
        </p>
      </div>
      <div className="day-body">
        <div className="day-edward">
          <Edward mood={on.act.mood} prop={on.act.prop} face={on.act.face} shape={on.act.shape as Record<string, unknown> | undefined} move={on.act.move ? { name: on.act.move, n: now } : null} />
          <time aria-hidden="true">{on.time}</time>
        </div>
        <ol ref={list}>
          {MOMENTS.map((m, i) => (
            <li key={m.time} data-on={i === now || undefined}>
              <time>{m.time}</time>
              <h3>{m.title}</h3>
              <p>{m.words}</p>
              <div className="shows">{m.shows}</div>
              <Tag of={m.of} />
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
