"use client";

import { useState } from "react";
import ready from "@/lib/clay/shapes.json";
import { Edward } from "./Edward";
import { Tag } from "./Tag";

const SHAPES = ["whale", "snail", "cloud", "gift", "saturn", "plane"] as const;
const FACES = ["happy", "curious", "proud", "cheeky", "love", "surprised", "sleepy"] as const;
const MOVES = [
  ["wave", "wave"],
  ["dance", "dance"],
  ["toss", "toss his light"],
  ["sneeze", "sneeze"],
  ["sit", "sit down"],
] as const;

type Shape = (typeof SHAPES)[number] | null;

/** His shape file, one lump a line. */
function file(name: Shape) {
  if (!name) return "";
  const { parts, face, view } = ready[name] as { parts: unknown[]; face: unknown; view: unknown };
  const line = (v: unknown) => JSON.stringify(v).replace(/"(\w+)":/g, "$1: ").replace(/,(?=\w+: )/g, ", ").replace(/"/g, "'");
  return [`name: '${name}'`, "parts:", ...parts.map((p) => `  ${line(p)}`), `face: ${line(face)}`, `view: ${line(view)}`].join("\n");
}

function Looks() {
  const [shape, setShape] = useState<Shape>(null);
  const [face, setFace] = useState<string | null>(null);
  const [move, setMove] = useState<{ name: string; n: number } | null>(null);
  return (
    <div className="looks">
      <div className="looks-stage">
        <Edward shape={shape ? (ready[shape] as Record<string, unknown>) : null} face={face} move={move} />
      </div>
      <div className="looks-words">
        <h3>How he looks</h3>
        <p>
          He shapes himself out of clay, and every screen shows the same him.
          Here you get to choose. At home he does.
        </p>
        <fieldset>
          <legend>Shape</legend>
          <button type="button" aria-pressed={!shape} onClick={() => setShape(null)}>himself</button>
          {SHAPES.map((s) => (
            <button type="button" key={s} aria-pressed={shape === s} onClick={() => setShape(s)}>{s}</button>
          ))}
        </fieldset>
        <fieldset>
          <legend>Face</legend>
          {FACES.map((f) => (
            <button type="button" key={f} aria-pressed={face === f} onClick={() => setFace(face === f ? null : f)}>{f}</button>
          ))}
        </fieldset>
        <fieldset>
          <legend>Move</legend>
          {MOVES.map(([name, label]) => (
            <button
              type="button"
              key={name}
              onClick={() => {
                setShape(null); // these moves need his arms and legs
                setMove({ name, n: Date.now() });
              }}
            >
              {label}
            </button>
          ))}
        </fieldset>
        {shape && (
          <details>
            <summary>The whole {shape}, as he would write it</summary>
            <pre tabIndex={0}>{file(shape)}</pre>
          </details>
        )}
        <Tag of="body" />
      </div>
    </div>
  );
}

const STEPS = [
  ["Something keeps failing", "He counts his own mistakes. Twice is a pattern."],
  ["He writes it down", "A wish, with the evidence, on a list you can read and add to."],
  ["He builds it", "In a separate copy of his code, never the one that is running."],
  ["It has to pass", "Tests and a judgement check run from outside the copy he changed."],
  ["It goes live", "You merge it, or you let him do that too. He tells you what is new."],
  ["Or he goes back", "If the new version breaks, he returns to the one before."],
];

export function Decides() {
  return (
    <section className="decides" id="decides">
      <h2>Three things he decides for himself</h2>
      <Looks />
      <div className="behaves">
        <div>
          <h3>How he behaves</h3>
          <p>
            The words he runs on are his to edit. He sees what you did with the
            things he told you, draws his own lesson and rewrites the line. Every
            version is kept, with his reason, and any of them can come back.
          </p>
          <Tag of="lessons" />
        </div>
        <figure>
          <figcaption>speaking-up, version 4</figcaption>
          <p><del>Tell them about a deadline the day it comes in.</del></p>
          <p><ins>Tell them about a deadline while there is still time to act on it, and not during dinner.</ins></p>
          <footer>“Three reminders at 7 pm, none opened until morning. I was being prompt, not useful.”</footer>
        </figure>
      </div>
      <div className="evolves">
        <h3>How he evolves</h3>
        <p>When he can’t do something you needed, he can build it.</p>
        <ol>
          {STEPS.map(([name, words]) => (
            <li key={name}>
              <b>{name}</b>
              <span>{words}</span>
            </li>
          ))}
        </ol>
        <Tag of="evolve" />
      </div>
    </section>
  );
}
