import Link from "next/link";
import { CAPABILITIES, WHERE, type Where } from "@/lib/capabilities";

const WAYS = ["His app", "iMessage", "Voice", "iPhone widget", "Your Mac’s screen", "Kitchen screen"];
const RUNS = ["answering you", "texting Parker", "looking for a vet", "tidying up"];
const HAS = [
  ["Memory", "Who said it, when, and whether it still holds"],
  ["A computer", "Shell, files and a browser"],
  ["Your day", "Calendar, reminders, messages, mail"],
  ["A journal", "What he did by himself, and why"],
];

/** How the parts fit: you, one Edward, what he has, and the one thing outside your Mac. */
export function Whole() {
  return (
    <section className="whole" id="whole">
      <h2>One Edward, however many things he’s doing</h2>
      <p className="lead">
        He can be in a chat, a text and an errand at once. Each part of him sees
        what the others are doing, so you hear one voice and never the same
        question twice.
      </p>
      <div className="map">
        <ul className="ways" aria-label="Where you reach him">
          {WAYS.map((w) => <li key={w}>{w}</li>)}
        </ul>
        <div className="mac">
          <p className="mac-name">Your Mac</p>
          <div className="one">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/edward/face.webp" alt="" width={96} height={96} />
            <b>Edward</b>
            <ul aria-label="What he is doing right now">
              {RUNS.map((r) => <li key={r}>{r}</li>)}
            </ul>
          </div>
          <dl>
            {HAS.map(([t, d]) => (
              <div key={t}>
                <dt>{t}</dt>
                <dd>{d}</dd>
              </div>
            ))}
          </dl>
        </div>
        <div className="cloud">
          <b>Claude</b>
          <p>The model he thinks with. It sees what each request needs, and it’s the only outside service he can’t do without.</p>
        </div>
      </div>
    </section>
  );
}

/** What is in the download, said plainly. */
export function Included() {
  const all = Object.values(CAPABILITIES);
  return (
    <section className="included" id="included">
      <h2>What comes with the free version</h2>
      <p className="lead">
        Some of the original Edward is tied to one home and one person’s
        accounts, so it stays there. The rest is yours.
      </p>
      <div className="lists">
        {(Object.keys(WHERE) as Where[]).map((where) => (
          <div key={where} data-where={where}>
            <h3><i aria-hidden="true" />{WHERE[where].title}</h3>
            <p>{WHERE[where].note}</p>
            <ul>
              {all.filter((c) => c.where === where).map((c) => <li key={c.name}>{c.name}</li>)}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}

export function Start() {
  return (
    <section className="start" id="get-started">
      <div>
        <h2>Bring him home</h2>
        <p>
          You need a Mac with Apple silicon that stays on, Homebrew and an
          Anthropic API key. Setup takes one script, and Claude Code can walk
          you through it.
        </p>
        <div className="hero-go">
          <a className="button" href="https://github.com/ben4mn/meet-edward">Get Edward on GitHub</a>
          <Link className="button quiet" href="/docs/beginner-guide">Step-by-step guide</Link>
        </div>
      </div>
      <pre tabIndex={0}>{`git clone https://github.com/ben4mn/meet-edward.git
cd meet-edward
./setup.sh
bash scripts/install-launchagents.sh

# then, on that Mac, open
http://localhost:3000`}</pre>
    </section>
  );
}
