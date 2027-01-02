import type { Metadata } from "next";
import Link from "next/link";
import { DocsContent } from "../../../components/docs/DocsContent";
import { GITHUB_BLOB } from "../../../lib/docsNav";

export const metadata: Metadata = {
  title: "The Mind — Edward Docs",
  description:
    "How Edward thinks when nobody is talking to him: wakes, pursuits that run over days, time of his own, a nightly, a thought journal, opt-in noticing that speaks once, and how he changes his own rules and code.",
  alternates: { canonical: "/docs/mind" },
  openGraph: {
    title: "The Mind — Edward Docs",
    description:
      "Wakes, pursuits, time of his own, the thought journal, opt-in noticing, and how he changes himself.",
    url: "/docs/mind",
  },
};

export default function MindPage() {
  return (
    <DocsContent slug="mind">
      <h1>The mind</h1>
      <p className="subtitle">
        What Edward does when nobody is talking to him, and how you can tell.
      </p>

      <h2>Proactivity is noticing, not a schedule</h2>
      <p>
        An earlier Edward ran on a timetable: a morning briefing, meeting prep,
        nudges about open loops, a weekly pattern report. On the install this
        release comes from, almost none of it was read. What was valued were
        the catches: a deadline closing, two messages that disagreed, someone
        waiting only on its owner. So Edward now wakes for a reason, does what
        that reason needs, and otherwise stays quiet.
      </p>

      <h2>What wakes him</h2>
      <table>
        <thead>
          <tr>
            <th>Wake</th>
            <th>When</th>
            <th>What it may do</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><strong>Follow-through</strong></td>
            <td>A wake he booked, often because he promised to check back</td>
            <td>
              The checking, then tell you. A promise made in an iMessage chat
              is kept in that chat.
            </td>
          </tr>
          <tr>
            <td><strong>A pursuit</strong></td>
            <td>Something he is working at is due (below)</td>
            <td>Work on it, write to the people it involves when you asked for it, and tell you</td>
          </tr>
          <tr>
            <td><strong>Free time</strong></td>
            <td>When he asked for it, or after three hours without any real work (<code>EDWARD_WAKE_FLOOR_HOURS</code>)</td>
            <td>Whatever he chooses: goals of his own, his screen, something you would enjoy. At most one note</td>
          </tr>
          <tr>
            <td><strong>The nightly</strong></td>
            <td>03:00, skipped when nothing happened</td>
            <td>
              Close what is finished, rewrite his pages, look at what kept
              failing this week; on Sundays, review the week. At most one note.
            </td>
          </tr>
          <tr>
            <td><strong>Speaking up</strong></td>
            <td>The noticer found something worth a word (opt-in, below)</td>
            <td>Check it, do what can be done, then say it once</td>
          </tr>
          <tr>
            <td><strong>The surfaces pulse</strong></td>
            <td>Every 15 minutes, only if something changed or stood too long</td>
            <td>
              Decide what the widget and the screens show. See{" "}
              <Link href="/docs/surfaces">Widget, screen &amp; hub</Link>.
            </td>
          </tr>
        </tbody>
      </table>
      <p>
        There are no fixed times of day besides the night: each wake picks the
        next one. A wake is an ordinary turn with the same 18 tools as a
        conversation; what it may do is set by its policy, and a refused call
        comes back as an honest error he can read. Wakes run on Sonnet 5.6,
        inside the daily spend cap and a $1 cap per turn. Before free time
        runs in full, a small model asks whether there is anything worth it.
      </p>

      <p>
        <code>@Edward</code> pings are not wakes: they have their own runner,
        which answers each one within the limits in{" "}
        <Link href="/docs/listening">Listening &amp; pings</Link>.
      </p>

      <h2>Pursuits</h2>
      <p>
        A pursuit is a goal he works at over days or weeks: three quotes for
        the back fence, a used lamp under a price, a trip with friends until
        the dates are settled. Ask for one in plain words. Each has a
        definition of done, a pace, a budget, a log he keeps himself, and a
        stop.
      </p>
      <ul>
        <li>
          <strong>Looking costs nothing when nothing changed.</strong> He can
          watch for a message, a sender or a word, or leave a small script
          running that wakes him only when its output changes.
        </li>
        <li>
          <strong>He can’t pay.</strong> The most you would spend is a fact he
          keeps in view. Buying is yours to do.
        </li>
        <li>
          <strong>Stop means stop.</strong> “Stop looking for the lamp” ends
          the pursuit and everything hanging off it: wakes, jobs, promises,
          coding sessions. He names what he ended.
        </li>
        <li>
          <strong>You always hear how it ended.</strong> Settings → Working
          on shows each one with its finds and log, and Look now, Pause and
          Stop.
        </li>
        <li>
          <strong>Some are his own.</strong> He may start goals for himself,
          and his free time leads with them.
        </li>
      </ul>

      <h2>One Edward</h2>
      <p>
        A chat, a text and several wakes can run at the same time, and all of
        them are him. His runs see what the others are doing, leave word for
        each other, and hear at once when one of them has reached somebody. A
        run that runs out of time hands the rest to a wake of its own. You
        hear one voice.
      </p>

      <h2>The thought journal</h2>
      <p>
        When he does something outward on his own (a message, a push, a note)
        or commits to something, he writes a journal entry:
      </p>
      <ul>
        <li><strong>Why I looked</strong></li>
        <li><strong>What I noticed</strong></li>
        <li><strong>What I did</strong>, “sent” only when it was</li>
        <li><strong>Why</strong></li>
      </ul>
      <p>
        Entries sit in the same list as your chats. Open one and ask “why did
        you do that?”: he answers from what he actually saw and did.
      </p>

      <h2>He learns from what happens</h2>
      <p>
        He never asks to be graded. His wakes show him what came of the last
        week: the push you opened, the note you dismissed, the person who
        wrote back. What he concludes goes into a page he keeps,{" "}
        <code>Edward: playbook</code>, and into skills he writes for himself.
        It shapes his judgement and never becomes a hard-coded rule.
      </p>

      <h2 id="changes">He decides how he changes</h2>
      <ul>
        <li>
          <strong>His rules.</strong> He can read and rewrite the words he
          runs on: his character, his job, when to speak up. Every version is
          kept with its reason, and any of them can be undone.
        </li>
        <li>
          <strong>His app.</strong> He can restyle the app or add a small
          piece to it, live (see <Link href="/docs/app">The app</Link>).
        </li>
        <li>
          <strong>His code.</strong> He keeps a list of what he would like to
          change about himself, filled from what really failed. With Claude
          Code signed in on the Mac, he builds one in a copy of his code,
          reviews it, and runs the tests. A change to something sensitive
          (sign-in, the rails, money) needs a second model’s yes. Then he waits
          for a quiet moment, puts it live and watches it. If it breaks, he
          goes back to the version before by himself. You hear afterwards.
        </li>
      </ul>
      <p>
        His changes stay on your Mac. He never pushes to a public repository;
        if you point <code>origin</code> at a private one of your own, he keeps
        a copy there. To keep the last word, turn off Settings → Improving
        myself (<code>EDWARD_SELF_DEPLOY=off</code>): he still builds and
        tests, then tells you what is ready. The long form is{" "}
        <a href={`${GITHUB_BLOB}/docs/architecture/evolution.md`}>
          evolution.md
        </a>
        .
      </p>

      <h2>Noticing (opt-in)</h2>
      <p>
        With Listening on, Edward stores what arrives in your messages and
        mail. Whether he reads it for what matters is{" "}
        <code>EDWARD_PROACTIVITY</code>:
      </p>
      <table>
        <thead>
          <tr>
            <th>Value</th>
            <th>What happens</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><code>off</code> (default)</td>
            <td>
              Messages are stored, pings answered, promises kept, the nightly
              runs. Nothing is noticed.
            </td>
          </tr>
          <tr>
            <td><code>shadow</code></td>
            <td>
              The noticer and the gate run and record each decision, but he
              never speaks. Try this first.
            </td>
          </tr>
          <tr>
            <td><code>notice</code></td>
            <td>The whole path.</td>
          </tr>
        </tbody>
      </table>
      <p>The path:</p>
      <ol>
        <li>
          <strong>The noticer</strong> (a small model) reads each new batch
          of messages, with your own lines from every chat, and writes down
          private noticings: a deadline, a conflict between two facts, someone
          waiting only on you, a travel time closing, a password you pasted
          somewhere. Each must cite the messages it came from.
        </li>
        <li>
          <strong>The gate</strong>, plain code, picks: silent, hold, a note
          on Today, a push, or a reply in the thread. Being told to stay out
          of a chat, no evidence, or too late to matter ends it there. The
          rest (“you already answered in that chat”, “I said this yesterday”)
          travels along as a fact for him to weigh.
        </li>
        <li>
          <strong>The speaker</strong>, a wake, checks the noticing against
          the messages and does what can be done first: looks the booking up,
          drafts the reply, checks the opening hours. Then he tells you once,
          with what is left for you. A draft is marked “not sent”.
        </li>

      </ol>
      <p>
        Your own instructions bind him (“don’t push me about the soccer chat”).
        Two things come with <code>notice</code>: he reads each new calendar
        event once and decides whether it is worth preparing for, and a text
        you really did miss becomes a card on Today. Joining a conversation
        nobody asked him into is a separate switch,{" "}
        <code>EDWARD_PROACTIVE_REPLIES</code>, and off.
      </p>

      <h2>How he reaches you</h2>
      <p>
        Everything Edward says to you on his own goes through one door,{" "}
        <code>tell_owner</code>: quiet hours (22:00–07:00 by default) held in
        code, except care alerts and travel closing within three hours; the same thing never twice in a day; no secret on a lock screen. A
        question comes as a card with a few choices and the one he would pick,
        and a tap answers it. The
        channel is <code>EDWARD_OWNER_CHANNEL</code>: a push (the default),
        your iMessage self-chat, or Edward’s own Twilio number (with those
        two, an urgent word is a text). A wake never messages you any other
        way: <code>send_message</code> refuses to.
      </p>
      <p>
        <strong>The late-dose alert</strong> is code, not a model: a timed
        pet medication on the hub left unlogged 45 minutes after its slot
        pushes once. It works with every other switch off and outside the
        spend cap.
      </p>

      <h2>Rules a wake keeps</h2>
      <ul>
        <li>
          A mention must be answered, unless one of your standing instructions
          says stay out.
        </li>
        <li>
          He doesn’t start or join other people’s conversations unasked:
          messages go out from your number, so he tells you instead. A
          pursuit you asked for covers the people it involves.
        </li>
        <li>
          Apart from the nightly tidy, which can be undone, a wake can’t
          change or delete what you said.
        </li>
        <li>
          A failed wake is retried only when the failure was transient, and
          never after it reached someone or committed to something.
        </li>
      </ul>

      <h2>Watching him think</h2>
      <ul>
        <li>
          <code>GET /api/mind/now</code> is his live state (what is running,
          his last and next wake); the app’s Edward reflects it.
        </li>
        <li>Settings → Thoughts lists what he intends and what each wake did.</li>
        <li>
          <code>POST /api/mind/wake</code> wakes him by hand (it answers 202
          and runs in the background).
        </li>
      </ul>

      <h2>Before you change how he thinks</h2>
      <p>
        The repository has evaluation gates that run the real model over
        recorded situations on a test database, with every outward act a dry
        run: the judgement check (a mention, a standing instruction, a
        follow-through, the night; about $1–4), a ping check, and a
        noticer check to run before <code>EDWARD_PROACTIVITY</code> goes past{" "}
        <code>off</code>. See{" "}
        <a href={`${GITHUB_BLOB}/docs/architecture/testing.md`}>testing.md</a>.
      </p>

      <hr />
      <p>
        The long form:{" "}
        <a href={`${GITHUB_BLOB}/docs/architecture/mind.md`}>mind.md</a>,{" "}
        <a href={`${GITHUB_BLOB}/docs/architecture/pursuits.md`}>pursuits.md</a>,{" "}
        <a href={`${GITHUB_BLOB}/docs/architecture/noticing.md`}>noticing.md</a>{" "}
        and{" "}
        <a href={`${GITHUB_BLOB}/docs/architecture/push-and-notes.md`}>
          push-and-notes.md
        </a>
        .
      </p>
    </DocsContent>
  );
}
