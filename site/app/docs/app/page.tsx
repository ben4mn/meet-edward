import type { Metadata } from "next";
import Link from "next/link";
import { DocsContent } from "../../../components/docs/DocsContent";
import { Screenshot } from "../../../components/docs/Screenshot";

export const metadata: Metadata = {
  title: "The App — Edward Docs",
  description:
    "Edward's app: Today as the front door, Chat with a work rail that shows his reasoning and tools live, voice memos and live voice, the Edward tab, and push notifications with quiet hours.",
  alternates: { canonical: "/docs/app" },
  openGraph: {
    title: "The App — Edward Docs",
    description:
      "Today, Chat with a live work rail, voice, the Edward tab and push notifications.",
    url: "/docs/app",
  },
};

export default function AppPage() {
  return (
    <DocsContent slug="app">
      <h1>The app</h1>
      <p className="subtitle">
        Three tabs, three questions: what needs me, let’s talk, and what is
        Edward up to.
      </p>
      <p>
        Edward’s app is a progressive web app served by your Mac on port
        3000. Open it in any browser, or install it on your phone’s home
        screen (that needs an <code>https://</code> address; see{" "}
        <Link href="/docs/getting-started">Quick start</Link>). The same
        Edward, with the same memory and conversations, is behind every
        surface: the app, voice, iMessage, the widget and the screens.
      </p>

      <h2>Today</h2>
      <p>
        Where the app opens: Edward, one line, one card, and the box to write
        to him.
      </p>
      <ul>
        <li>
          <strong>One line</strong>: his greeting, what he listens to and what
          today cost, or what is wrong if something is.
        </li>
        <li>
          <strong>One thing that needs you</strong>, with its action on the
          card: a late pet dose, a text you missed, a reply held for your
          approval, a question of his with choices to tap. Do one and the next
          comes in. “And 2 more” shows them all. Cards never flood: one per
          thread, and every card can be put away.
        </li>
        <li>
          <strong>The list</strong>: your chats, his own thoughts, his
          errands, and his texts and calls with others, newest first. He names
          them himself and gathers what belongs together. Three filters:
          Everything, You and me, On my own.
        </li>
      </ul>
      <Screenshot
        src="/screenshots/today-desktop.png"
        alt="Today on desktop: Edward's greeting and one thing that needs Ellis, beside a list of chats, calls and what Edward did on his own"
        width={1600}
        height={1000}
        caption="Today: one thing at a time that needs you, beside your chats and what he did on his own. (Ellis and everyone else here is invented.)"
      />
      <p>
        A send is never a keyboard shortcut: it goes out from your number, so
        it is always a deliberate tap, and the card says “Sent” only when the
        message was delivered.
      </p>

      <h2>Chat</h2>
      <ul>
        <li>
          <strong>The work rail.</strong> Above each answer, one timeline of
          what he did to get there, live: memory searches, each reasoning
          step by its heading, every tool call in plain words (“Opened
          example.com”, “Searched memory for …”, “Texted Parker”), code and
          its output, plans. When the answer starts, it folds into a receipt
          (“Thought for 14s · searched memory · opened 2 pages”), and a tap
          reopens it. His thinking and tool use are always visible; that is a
          design rule, not a debug option.
        </li>
        <li>
          <strong>Answers he draws.</strong> When a picture, a picker or a
          small calculator beats a paragraph, he writes one and it appears in
          the answer, live. It runs in a sealed frame with no access to your
          session or the network, and acts only when you tap.
        </li>
        <li>
          <strong>Reactions</strong>, in both directions. Yours don’t start a
          turn; he sees them the next time you talk.
        </li>
        <li>
          <strong>His own records.</strong> Open anything he did on his own to
          see what started it, his thoughts in order, what came of it, the
          time and the cost. “Why did you do that?” turns it into a chat.
        </li>
        <li>
          <strong>Drafts and attachments</strong> stay with their thread;
          what you type while he is answering waits in a queue, and Stop
          halts the turn in flight.
        </li>
        <li>
          <strong>Links</strong>: <code>/chat?c=&lt;id&gt;</code> is a
          conversation, <code>?prompt=</code> fills the composer without
          sending, <code>?voice=1</code> opens live voice.
        </li>
      </ul>

      <Screenshot
        src="/screenshots/chat-desktop.png"
        alt="Chat on desktop: a conversation with the work rail open above Edward's answer, showing his reasoning and every tool call"
        width={1600}
        height={1000}
        caption="The work rail: every step he took, including the one that failed."
      />

      <h2>Voice</h2>
      <p>
        With <code>ELEVENLABS_API_KEY</code> (and{" "}
        <code>ELEVENLABS_VOICE_ID</code> for the voice he speaks in) and the
        Voice skill on:
      </p>
      <ul>
        <li>
          <strong>Voice memos</strong>: the mic button records a memo, posted
          as a playable attachment with its transcript, or transcribed into
          the text box.
        </li>
        <li>
          <strong>Live voice</strong>: a hands-free (or hold-to-talk)
          conversation. Edward streams captions as you speak, answers out
          loud, says a short bridge line when he needs a moment, and stops
          when you talk over him. A long task hands off (“I’ll keep working on
          that”) and carries on in the background.
        </li>
        <li>
          <strong>Just listening</strong>: ask him to take something down (an
          inventory, a meeting, a walk) and he writes each line to a file
          without answering, until you say his name.
        </li>
        <li>
          <strong>Mic sensitivity</strong> has three levels; the default gates
          out the room’s background noise, such as a TV.
        </li>
      </ul>
      <p>
        Spoken turns use the <code>voice</code> route (Sonnet 5.6 at low
        effort) for a fast first word. Audio goes to ElevenLabs for speech to
        text and back.
      </p>

      <h2>Phone calls</h2>
      <p>
        Edward can ring a place for you, press the menu keys, wait on hold and
        tell you how it went, with the transcript in Settings → Calls. He says
        he is an AI assistant. People can ring him too, and you get a readout
        of each call; a caller learns nothing about your life from him, since
        a number can be faked. Calls are off until you set them up: they need
        an ElevenLabs key, a Twilio number and a public HTTPS address, and
        are billed by those two. See{" "}
        <Link href="/docs/configuration#off-by-default">Configuration</Link>.
      </p>

      <h2>He can change this app</h2>
      <p>
        Tell him the app is too blue, or leave him to have opinions of his
        own. He can restyle it or add a small piece to it, and it shows up
        within seconds, with no build. Every version is kept and can be
        undone, a change that freezes the app comes off by itself, and{" "}
        <code>?plain=1</code> shows the app without his touches.{" "}
        <code>EDWARD_APP_LAYER=off</code> turns them off.
      </p>

      <h2>Settings</h2>
      <p>
        Every switch with its value, on one page, in closed groups. Search it,
        or say what you want changed (“be quieter at night”) and hand that to
        him: he can turn the same switches, and the page shows what changed
        lately, who changed it, and Undo. The safety switches stay with you.
        Behind the switches are the panels:
      </p>
      <table>
        <thead>
          <tr>
            <th>Room</th>
            <th>What is in it</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Mind</td>
            <td>His thoughts and wakes, the journal, the model, skills, servers</td>
          </tr>
          <tr>
            <td>Memory</td>
            <td>Memories (with where each came from), documents, files, databases</td>
          </tr>
          <tr>
            <td>Attention</td>
            <td>Listening (messages and mail), notifications, Gmail, Alexa</td>
          </tr>
          <tr>
            <td>Work</td>
            <td>Working on (his pursuits), coding sessions, calls, events, Improving myself, money</td>
          </tr>
          <tr>
            <td>House</td>
            <td>Locale (your time zone), version and what’s new, the hub’s photos</td>
          </tr>
        </tbody>
      </table>
      <Screenshot
        src="/screenshots/edward-tab-desktop.png"
        alt="Settings on desktop: quiet hours, notifications, models, memory and the rest, each with its value"
        width={1600}
        height={1000}
        caption="Settings: every switch with its value."
      />
      <p>
        Every status line comes from a real signal. Edward’s animation makes
        the same promise: he looks busy only when something is running.
      </p>

      <h2 id="mac">Edward for Mac (optional)</h2>
      <p>
        An app that gives him a body on your desktop. He stands by the Dock,
        says things in a bubble, and is otherwise this same app in a window.
        It runs on the Mac he lives on, or on another that can reach it.
        There is no download: you build it yourself, which needs Xcode.
      </p>
      <pre>
        <code>bash desktop/scripts/build-app.sh</code>
      </pre>
      <ul>
        <li>
          It installs <code>~/Applications/Edward.app</code>. Open it, give
          it your Edward’s address, and sign in with your password.
        </li>
        <li>
          <strong>Click him</strong> to type a line, talk, hide him or open
          Settings. The microphone waits for “Talk to me”.
        </li>
        <li>
          <strong>Where you put him is home.</strong> He keeps to one part of
          the screen, and hides while you present or watch something full
          screen.
        </li>
        <li>
          Updates, your other Macs and signing are in{" "}
          <a href="https://github.com/ben4mn/meet-edward/blob/main/docs/architecture/desktop.md">
            desktop.md
          </a>
          .
        </li>
      </ul>

      <h2>Push notifications</h2>
      <ul>
        <li>
          Web Push to the devices where you allowed it, once you set VAPID
          keys and turn on the Push Notifications skill.
        </li>
        <li>
          Everything Edward sends on his own goes through one door: quiet
          hours (22:00–07:00 by default) hold it until morning, except a late
          pet dose or travel closing within three hours; the same thing is never said twice in a day; and nothing secret goes on your lock screen.
        </li>
        <li>
          Every push is logged with where its tap leads, and the tap goes
          there.
        </li>
        <li>
          Notes that can wait land on Today instead of buzzing your phone.
        </li>
      </ul>
    </DocsContent>
  );
}
