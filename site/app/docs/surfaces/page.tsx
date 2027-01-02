import type { Metadata } from "next";
import Link from "next/link";
import { DocsContent } from "../../../components/docs/DocsContent";
import { Screenshot } from "../../../components/docs/Screenshot";
import { GITHUB_BLOB } from "../../../lib/docsNav";

export const metadata: Metadata = {
  title: "Widget, Screen & Hub — Edward Docs",
  description:
    "Where Edward shows himself beyond chat: an iPhone widget through Scriptable, his own stage on the host Mac's screen, and an optional household hub for a kitchen or pet station, all composed by his own judgment.",
  alternates: { canonical: "/docs/surfaces" },
  openGraph: {
    title: "Widget, Screen & Hub — Edward Docs",
    description:
      "An iPhone widget, his stage on the Mac's screen, and an optional household hub.",
    url: "/docs/surfaces",
  },
};

export default function SurfacesPage() {
  return (
    <DocsContent slug="surfaces">
      <h1>Widget, screen &amp; hub</h1>
      <p className="subtitle">
        Where Edward shows himself, and decides for himself what to show.
      </p>

      <h2>The pulse</h2>
      <p>
        Edward decides what his surfaces show, the way you would decide what
        to pin to a fridge: there is no fixed layout. Every 15 minutes a
        check in code looks at what feeds them (the pet board, your calendar,
        the widget, the screens, who is at the hub). Only when something changed, or a scene has stood for three hours, does
        he take a turn to decide what to show; most ticks cost nothing. The
        pulse never pushes: at most it leaves a note. If it fails or
        the day’s budget is spent, a plain fallback card stands in.
      </p>

      <h2>His body</h2>
      <p>
        Edward is a small round robot most of the time. He can mold himself
        into anything else, the way you would with clay, and every screen shows
        it: an umbrella when it is about to rain, a teapot when you want a quiet
        night. Nothing in the code says which. What the animation shows is always true: he looks
        busy only when something is running, and he rests when he is alone.
      </p>

      <h2>The iPhone widget</h2>
      <p>
        A home-screen widget through the{" "}
        <a href="https://scriptable.app">Scriptable</a> app. Edward fills it
        with sections (a title, lines, stats, a countdown) or draws a whole
        picture for it. A section can carry an end time and disappears by
        itself when it passes, and he remembers what he has already shown.
        Until he writes anything, the widget shows your upcoming events in
        your time zone.
      </p>

      <h3>Setting it up</h3>
      <ol>
        <li>
          Turn on the <strong>iOS Widget</strong> skill (Settings → Skills).
        </li>
        <li>
          Install Scriptable and copy{" "}
          <a href={`${GITHUB_BLOB}/scriptable/edward-widget.js`}>
            <code>scriptable/edward-widget.js</code>
          </a>{" "}
          into a new script.
        </li>
        <li>
          Fill in your public address and your widget token: while signed
          in, open <code>/api/widget/token</code> on your Edward.
        </li>
        <li>Add a Scriptable widget to your home screen and pick the script.</li>
      </ol>
      <div className="note caution">
        <p>
          <strong>Treat the widget token like your password.</strong> Besides
          the widget, it can chat with Edward as you (
          <code>POST /api/widget/chat</code>, which{" "}
          <code>scriptable/edward-chat.js</code> uses). Put it only on your
          own devices; if it leaks, replace it with{" "}
          <code>POST /api/widget/token/regenerate</code> while signed in.
        </p>
      </div>

      <h2>His screen</h2>
      <p>
        <code>/screen</code> is Edward’s stage, meant for a display near the
        host Mac (or any browser you like). It is a scene of up to eight
        pieces he places himself (words, notes, lists, a countdown or timer,
        a picture, a video, your calendar, the pet board, a clock), with
        Edward standing in it, the lines he says, and, while a wake or the
        pulse is running, what he is thinking: tool names and scrubbed
        reasoning, never their arguments or results.
      </p>
      <Screenshot
        src="/screenshots/screen-desktop.png"
        alt="Edward stands on a note he wrote, beside a headline, a picture and a list for tomorrow"
        width={1600}
        height={1000}
        caption="A scene he arranged on a quiet evening."
      />
      <ul>
        <li>
          <strong>It is his.</strong> He is encouraged to change it, and his free time is partly for
          it.
        </li>
        <li>
          <strong>Your ask holds it.</strong> Ask him to put something up and
          it stays until the hold lapses; his own turns can’t replace it,
          though he can still say a line.
        </li>
        <li>
          <strong>His lines</strong> can be spoken aloud, never during quiet
          hours.
        </li>
        <li>
          <strong>Click him to talk.</strong> A click on Edward starts live
          voice right there, once voice is set up.
        </li>
        <li>
          <strong>Opening it</strong>: open <code>/screen</code> yourself in
          any browser. With the Chrome hands on, Edward finds or opens it as
          a tab in your Chrome, sized to the desktop (never a full-screen
          Space).
        </li>
      </ul>

      <h2>The household hub (optional)</h2>
      <p>
        <code>/hub</code> is a touchscreen page for a kitchen: a thin client,
        with all the logic on the host Mac. Photos rest on the frame. A touch
        brings home: the time, today’s plans, a month calendar and the apps.
        An app grows out of its icon, and one button in one place always goes
        back. The reference build is a Raspberry Pi with a 7″ touchscreen in
        Chromium’s kiosk mode (
        <a href={`${GITHUB_BLOB}/docs/pi-hub-setup.md`}>pi-hub-setup.md</a>
        ); any kiosk-mode browser on <code>/hub</code> works.
      </p>
      <Screenshot
        src="/screenshots/hub-kiosk.png"
        alt="The household hub: the time, today's plans, a month calendar, a note from Edward and a row of ten apps"
        width={1600}
        height={900}
        caption="The hub on a 7″ touchscreen. The dog food is on the porch."
      />
      <table>
        <thead>
          <tr>
            <th>App</th>
            <th>What it does</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Calendar, Clock, Timers</td>
            <td>The shared calendar, kitchen timers</td>
          </tr>
          <tr>
            <td>Groceries</td>
            <td>A shared list</td>
          </tr>
          <tr>
            <td>Weather, YouTube</td>
            <td>The forecast, and videos</td>
          </tr>
          <tr>
            <td>Photos, Draw</td>
            <td>The household’s album, and a drawing pad</td>
          </tr>
          <tr>
            <td>Edward</td>
            <td>Voice. It runs as someone in your home, not as you</td>
          </tr>
          <tr>
            <td>Settings</td>
            <td>The panel’s own controls</td>
          </tr>
        </tbody>
      </table>
      <p>
        Edward and the people at home leave each other notes on the counter. A
        note never takes the screen over, and stays until someone taps “Got
        it”. Pets have a page of their own, <code>/hub/pets</code>: tap to log
        a meal or a dose.
      </p>

      <h3>Built so alerts stay rare</h3>
      <ul>
        <li>
          Food given “twice daily, whenever” <strong>never</strong> goes
          overdue. Only timed doses (a dog’s 06:00 and 18:00 medication) can.
        </li>
        <li>
          A dose more than four hours late stops alerting, but is still
          recorded.
        </li>
        <li>
          Status colours never change with a person’s theme: “overdue” looks
          the same whoever is at the screen.
        </li>
        <li>
          An item copied from, say, a pet-sitter’s note shows a “needs
          review” badge until someone confirms it.
        </li>
        <li>
          A timed dose still unlogged 45 minutes after its slot pushes you
          once per pet and slot, from code, outside quiet hours and the spend
          cap, unless someone is standing at the hub.
        </li>
      </ul>
      <h3>Setting it up</h3>
      <ul>
        <li>
          <strong>Pets and care</strong> come from a seed file: copy{" "}
          <code>backend/hub_seed.example.json</code> (a fictional dog and a
          cat), describe your own, and set <code>EDWARD_HUB_SEED</code>.
        </li>
        <li>
          <strong>People</strong>: <code>EDWARD_HOUSEHOLD</code>,
          comma-separated, you first. With two or more, the hub shows a
          who-toggle and themes by person.
        </li>
        <li>
          <strong>Photos</strong> for the screensaver live in{" "}
          <code>~/edward-photos</code> on the host Mac; upload them in Settings → Hub Photos. A photos-only second login for
          someone else in the house (<code>/photos</code>) is off unless{" "}
          <code>PHOTO_DOOR_PASSWORD_HASH</code> is set.
        </li>
        <li>
          <strong>Over plain HTTP on your network</strong>, the kiosk browser
          needs{" "}
          <code>--unsafely-treat-insecure-origin-as-secure=http://my-mac.local:3000</code>
          , or the microphone, the wake lock and the sign-in cookie silently
          fail.
        </li>
      </ul>
      <p>
        The hub signs in with your normal password, so it deliberately has no
        controls that change Edward himself (no restart button, no skill
        switches).
      </p>

      <hr />
      <p>
        The long form:{" "}
        <a href={`${GITHUB_BLOB}/docs/architecture/screen-and-browser.md`}>
          screen-and-browser.md
        </a>{" "}
        and <a href={`${GITHUB_BLOB}/docs/architecture/hub.md`}>hub.md</a>.
        For the pulse’s place among his wakes, see{" "}
        <Link href="/docs/mind">The mind</Link>.
      </p>
    </DocsContent>
  );
}
