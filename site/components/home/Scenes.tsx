"use client";

// The film, at the reader's own pace: one sky that stays put, one live Edward under it, and a scene for every stretch of
// scrolling. Everyone in it is invented.

import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import ready from "@/lib/clay/shapes.json";
import type { Capability } from "@/lib/capabilities";
import { Clouds, Stars, Words } from "../Sky";
import { Edward } from "./Edward";
import { Tag } from "./Tag";

type Shape = Record<string, unknown>;
interface Pose { mood: "idle" | "listen" | "work" | "sleepy" | "speak"; face: string | null; turn: number | null; shape: Shape | null; move: { name: string; n: number } | null }
type Cue = [ms: number, change: Partial<Omit<Pose, "move">> & { beat?: string }];
const REST: Pose = { mood: "idle", face: null, turn: null, shape: null, move: null };

const WEEK: [day: string, why: string, shape: keyof typeof ready][] = [
  ["Mon", "It rained all day.", "cloud"],
  ["Tue", "You had a flight to catch.", "plane"],
  ["Wed", "You wanted a quiet night.", "teapot"],
  ["Thu", "The Wi-Fi was slow.", "snail"],
  ["Fri", "You finished the report.", "trophy"],
  ["Sat", "No reason.", "duck"],
  ["Sun", "Go to bed.", "moon"],
];

const CHAT: [who: "me" | "him", text: string, ms: number][] = [
  ["me", "be honest. one more episode?", 300],
  ["him", "It’s 12:41.", 1300],
  ["me", "that’s not a no", 2500],
  ["him", "Your run is at 6:30. You told me to be mean about it.", 3600],
  ["me", "when did i say that", 5400],
  ["him", "Tuesday. Your words: “be mean about it.”", 6500],
  ["me", "ok goodnight 🙄", 8300],
  ["him", "Goodnight, Ellis.", 9200],
  ["me", "…are you asleep", 11400],
  ["him", "No episodes.", 12600],
];

const at = (s: number) => ({ "--d": `${s}s` }) as CSSProperties;

interface Scene { id: string; title: string; night?: boolean; of: Capability; cues: Cue[]; shows: ReactNode }

const SCENES: Scene[] = [
  {
    id: "remembers",
    title: "You tell him something once.",
    of: "memory",
    cues: [[100, { mood: "listen" }], [2600, { mood: "idle", beat: "nod" }]],
    shows: (
      <>
        <span className="pill pale pop" style={at(0.2)}>March</span>
        <div className="talk"><p className="bubble me pop" style={at(0.5)}>Dad turns 70 in October. He’s always wanted to see the stars properly.</p></div>
      </>
    ),
  },
  {
    id: "october",
    title: "He remembers.",
    night: true,
    of: "memory",
    cues: [[500, { beat: "stars" }], [3900, { beat: "aww", face: "love" }]],
    shows: (
      <>
        <span className="pill pale pop" style={at(0.2)}>October</span>
        <div className="talk">
          <p className="bubble him pop" style={at(0.6)}>Your dad’s 70th is Saturday. You said he’s always wanted to see the stars.</p>
          <p className="bubble him pop" style={at(1.9)}>There’s a cabin two hours out, and the sky will be clear. Want the link?</p>
          <p className="bubble blue pop" style={at(3.6)}>you remembered!!</p>
        </div>
      </>
    ),
  },
  { id: "looks", title: "He decides\nhow he looks.", of: "body", cues: [], shows: null },
  {
    id: "behaves",
    title: "He decides\nhow he behaves.",
    of: "lessons",
    cues: [[300, { turn: -18, beat: "reads" }], [1900, { beat: "swipe" }], [3300, { beat: "swipe" }], [4400, { turn: -4, beat: "shimmy" }]],
    shows: (
      <div className="card rules pop" style={at(0.3)}>
        <h3>My rules, by Edward</h3>
        <p style={at(2.2)}><del>Mention every email</del><ins>Speak up when it matters</ins></p>
        <p style={at(3.6)}><del>Always be formal</del><ins>Read the room</ins></p>
      </div>
    ),
  },
  {
    id: "evolves",
    title: "He decides\nhow he evolves.",
    of: "evolve",
    cues: [[200, { mood: "work", turn: -14 }], [5000, { mood: "idle", beat: "joyhop" }]],
    shows: (
      <div className="card checks pop" style={at(0.3)}>
        <h3>Improving myself</h3>
        <ul>
          {[["Noticed", "I can’t hear voice memos"], ["Built", "a way to listen"], ["Tested", "on my own time"], ["Live", "I can hear them now"]].map(([b, rest], i) => (
            <li key={b} style={at([0.9, 2, 3.1, 4.5][i])}>
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="12" /><path d="m7 12.4 3.4 3.4L17 9" /></svg>
              <span><b>{b}</b> {rest}</span>
            </li>
          ))}
        </ul>
      </div>
    ),
  },
  {
    id: "honest",
    title: "And he holds you to it.",
    night: true,
    of: "pings",
    cues: [[3600, { face: "smug" }], [6500, { face: "unimpressed" }], [9200, { face: null, mood: "sleepy" }], [12600, { mood: "idle", face: "unimpressed" }]],
    shows: null,
  },
];

/** He goes through his week by himself until someone picks a day. */
function Week({ on, show }: { on: boolean; show: (day: number | null) => void }) {
  const [day, setDay] = useState(0);
  const [mine, setMine] = useState(false);
  useEffect(() => {
    if (!on) {
      setMine(false);
      setDay(0);
      return;
    }
    show(day);
    if (mine) return;
    const t = setTimeout(() => setDay((d) => (d + 1) % 7), day === 5 ? 3400 : 2600);
    return () => clearTimeout(t);
  }, [on, day, mine, show]);
  return (
    <div className="week pop" style={at(0.3)}>
      <div role="group" aria-label="His week">
        {WEEK.map(([name, why], i) => (
          <button type="button" key={name} className="pill" aria-pressed={i === day} aria-label={`${name}: ${why}`} tabIndex={on ? 0 : -1} onClick={() => { setMine(true); setDay(i); }}>{name}</button>
        ))}
      </div>
      <p key={day}>{WEEK[day][1]}</p>
    </div>
  );
}

function Chat({ on }: { on: boolean }) {
  const [n, setN] = useState(CHAT.length);
  useEffect(() => {
    if (!on || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    setN(0);
    const timers = CHAT.map(([, , ms], i) => setTimeout(() => setN(i + 1), ms));
    return () => timers.forEach(clearTimeout);
  }, [on]);
  return (
    <>
      <span className="pill pale pop" style={at(0.1)}>12:41 am</span>
      <div className="talk late">
        {CHAT.slice(0, n).map(([who, text]) => <p key={text} className={`bubble ${who === "me" ? "blue" : "him"}`}>{text}</p>)}
      </div>
    </>
  );
}

export function Scenes() {
  const root = useRef<HTMLElement>(null);
  const [now, setNow] = useState(0);
  const [near, setNear] = useState(false);
  const [pose, setPose] = useState<Pose>(REST);
  const [day, setDay] = useState<number | null>(0);

  useEffect(() => {
    const el = root.current;
    if (!el) return;
    let frame = 0;
    const read = () => {
      frame = 0;
      const { top, height } = el.getBoundingClientRect();
      const view = window.innerHeight;
      setNear(top < view * 0.55 && top + height > view * 0.4);
      const through = -top / (height - view);
      setNow(Math.max(0, Math.min(SCENES.length - 1, Math.floor(through * SCENES.length))));
    };
    const ask = () => (frame ||= requestAnimationFrame(read));
    read();
    addEventListener("scroll", ask, { passive: true });
    addEventListener("resize", ask);
    return () => {
      cancelAnimationFrame(frame);
      removeEventListener("scroll", ask);
      removeEventListener("resize", ask);
    };
  }, []);

  useEffect(() => {
    setPose(REST);
    if (!near) return;
    const timers = SCENES[now].cues.map(([ms, { beat, ...change }]) =>
      setTimeout(() => setPose((p) => ({ ...p, ...change, move: beat ? { name: beat, n: Date.now() } : p.move })), ms),
    );
    return () => timers.forEach(clearTimeout);
  }, [now, near]);

  const scene = SCENES[now];
  const looks = scene.id === "looks" && near && day !== null;
  const night = scene.night || (looks && day === 6);
  return (
    <section className="scenes" ref={root} style={{ "--count": SCENES.length } as CSSProperties} data-night={night || undefined}>
      {SCENES.map((s, i) => <i key={s.id} id={s.id} className="mark" style={{ "--i": i } as CSSProperties} />)}
      <div className="stage sky">
        <div className="night" aria-hidden="true"><Stars /></div>
        <Clouds />
        <div className="stage-edward">
          <Edward mood={pose.mood} face={pose.face} turn={pose.turn} move={pose.move} shape={looks ? (ready[WEEK[day][2]] as Shape) : null} />
        </div>
        {SCENES.map((s, i) => (
          <div className="scene" key={s.id} data-on={(near && i === now) || undefined} aria-hidden={i !== now || undefined}>
            <h2><Words>{s.title}</Words></h2>
            {s.id === "looks" ? <Week on={near && i === now} show={setDay} /> : s.id === "honest" ? <Chat on={near && i === now} /> : s.shows}
            <Tag of={s.of} />
          </div>
        ))}
      </div>
    </section>
  );
}
