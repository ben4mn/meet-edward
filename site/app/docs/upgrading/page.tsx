import type { Metadata } from "next";
import Link from "next/link";
import { DocsContent } from "../../../components/docs/DocsContent";
import { GITHUB_BLOB } from "../../../lib/docsNav";

export const metadata: Metadata = {
  title: "Upgrading to Edward 2.0 — Edward Docs",
  description:
    "Move an Edward from the October 2026 release to 2.0 without losing what he knows: back up, pull, run setup, tidy .env, restart. What is new, what is gone, how to roll back, and the way from March 2026.",
  alternates: { canonical: "/docs/upgrading" },
  openGraph: {
    title: "Upgrading to Edward 2.0 — Edward Docs",
    description:
      "Move an October 2026 Edward to 2.0 without losing what he knows.",
    url: "/docs/upgrading",
  },
};

const UPGRADING = `${GITHUB_BLOB}/docs/UPGRADING.md`;

export default function UpgradingPage() {
  return (
    <DocsContent slug="upgrading">
      <h1>Upgrading to 2.0</h1>
      <p className="subtitle">
        Move an older Edward to this release without losing what he knows.
      </p>

      <p>
        Back up, pull, run <code>./setup.sh</code>, tidy <code>.env</code>,
        restart. The first start migrates the database in place. Plan on
        twenty minutes, most of it the app building itself. The full guide is{" "}
        <a href={UPGRADING}>docs/UPGRADING.md</a>; a fresh install needs none
        of this. From March 2026? Start{" "}
        <a href="#from-march">at the bottom</a>.
      </p>

      <h2>What you get</h2>
      <ul>
        <li>
          <strong>One Edward.</strong> A chat, a text and his own work see
          each other and leave word for each other.
        </li>
        <li>
          <strong>Time he paces himself</strong>, and{" "}
          <Link href="/docs/mind">pursuits</Link>: goals he works at over days.
        </li>
        <li>
          <strong>A say in himself</strong>: a body he can reshape, his own rules, his
          hand on his own app, and changes to his own code that go live on
          your Mac and come back out if they break.
        </li>
        <li>
          <strong>Phone calls, reactions, answers he draws</strong>, and a log
          that just listens.
        </li>
        <li>
          <strong>A calmer app</strong>: one need at a time, one list,
          settings on one page. And a new kitchen screen.
        </li>
        <li>
          <strong>Undo for memory changes</strong>, and a nightly sleep in
          place of the hourly upkeep.
        </li>
      </ul>

      <h2>What goes</h2>
      <p>
        Your memories, documents, conversations, files, scheduled events,
        wishlist, password, settings and macOS permissions are kept. These are
        gone:
      </p>
      <table>
        <thead>
          <tr>
            <th>October 2026</th>
            <th>Now</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>The Codex provider</td>
            <td>Every turn runs on the Claude API. <strong>If you used Codex, get an <code>ANTHROPIC_API_KEY</code> before you upgrade</strong></td>
          </tr>
          <tr>
            <td>The knowledge graph and its worker</td>
            <td>Gone. Your memories were never stored only there</td>
          </tr>
          <tr>
            <td>Background workers and Codex sessions</td>
            <td>Long work is a job in his own shell; coding sessions use Claude Code</td>
          </tr>
          <tr>
            <td>Hourly consolidation, “Which is right?” questions</td>
            <td>The nightly tidies memory</td>
          </tr>
          <tr>
            <td>One block of free time at 13:00</td>
            <td>He paces himself</td>
          </tr>
          <tr>
            <td>The menu-bar companion</td>
            <td>
              <Link href="/docs/app#mac">Edward for Mac</Link> replaces it
            </td>
          </tr>
          <tr>
            <td>The old hub pages</td>
            <td>One screen with apps. Old addresses still open the right one</td>
          </tr>
        </tbody>
      </table>

      <h2>1. Back up</h2>
      <pre>
        <code>{`PG="$(brew --prefix postgresql@16)/bin"
mkdir -p ~/edward-backups
"$PG/pg_dump" -Fc -d edward -f ~/edward-backups/edward-october-final.dump
"$PG/pg_restore" --list ~/edward-backups/edward-october-final.dump | head
cp .env ~/edward-backups/env-october
git rev-parse HEAD > ~/edward-backups/commit-october`}</code>
      </pre>
      <p>
        <strong>This dump is the way back</strong>: the first start drops the
        tables of the features above.
      </p>

      <h2>2. Pull and run setup</h2>
      <pre>
        <code>{`git pull
./setup.sh`}</code>
      </pre>
      <p>
        From the checkout that runs Edward. If you changed the code, commit
        your changes to a branch first and port them by hand: this release
        touches most files. Setup keeps your <code>.env</code> and now also
        makes the test database he needs to check his own changes (
        <code>--no-test-db</code> leaves it out).
      </p>

      <h2>3. Tidy .env</h2>
      <p>Delete these; nothing reads them now:</p>
      <ul>
        <li>
          <code>EDWARD_LLM_PROVIDER=codex</code>, the <code>CODEX_*</code>{" "}
          settings and <code>OPENAI_API_KEY</code>
        </li>
        <li>
          the old model names (<code>EDWARD_BACKGROUND_MODEL</code>,{" "}
          <code>EDWARD_VOICE_MODEL</code>, <code>EDWARD_MIND_MODEL</code> and
          their reasoning efforts); the Claude routes are{" "}
          <code>EDWARD_CLAUDE_&lt;PURPOSE&gt;_MODEL</code> and{" "}
          <code>_EFFORT</code>
        </li>
        <li>
          <code>GRAPHITI_*</code> and <code>GRAPH_WORKER_URL</code>
        </li>
      </ul>
      <p>New, and all optional:</p>
      <table>
        <thead>
          <tr>
            <th>Setting</th>
            <th>Default</th>
            <th>What it does</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><code>EDWARD_GUARDRAILS</code></td>
            <td><code>on</code></td>
            <td>One switch for the rails you already had (<Link href="/docs/guard-rails">Guard rails</Link>)</td>
          </tr>
          <tr>
            <td><code>EDWARD_WAKE_FLOOR_HOURS</code></td>
            <td><code>3</code></td>
            <td>How long he may go without real work before he is given time of his own. Raise it to spend less</td>
          </tr>
          <tr>
            <td><code>EDWARD_SELF_DEPLOY</code></td>
            <td><code>on</code></td>
            <td>He puts his own tested changes live. Nothing happens until Claude Code is signed in</td>
          </tr>
          <tr>
            <td><code>OPENROUTER_API_KEY</code></td>
            <td>unset</td>
            <td>A backup model while your Claude credit is out</td>
          </tr>
          <tr>
            <td><code>ELEVENLABS_AGENT_ID</code> and the other call settings</td>
            <td>unset</td>
            <td>Phone calls</td>
          </tr>
        </tbody>
      </table>
      <p>
        The daily cap is still $5 unless you set it. He has more time of his
        own now, so expect him to use more of it. His own work stops at the
        cap; yours has a reserve.
      </p>

      <h2>4. Restart</h2>
      <pre>
        <code>{`bash scripts/install-launchagents.sh   # also removes the old graph worker
./restart.sh`}</code>
      </pre>
      <p>
        By hand, <code>./restart.sh</code> is enough. Watch{" "}
        <code>/tmp/edward-backend.log</code>, then sign in as before. The app
        on your phone reloads itself onto the new version.
      </p>

      <h2>5. Look through Settings once</h2>
      <ul>
        <li>
          Your skills and what he listens to carry over: what was off stays
          off.
        </li>
        <li>
          <strong>The Chrome extension</strong>, if you use it: press Reload
          on it in <code>chrome://extensions</code>.
        </li>
        <li>
          <strong>The iPhone widget</strong>: copy{" "}
          <code>scriptable/edward-widget.js</code> into Scriptable again for
          the new version. Your token is unchanged.
        </li>
        <li>
          <strong>Gmail</strong> stays connected, and you can add other
          accounts beside it.
        </li>
      </ul>

      <h2>Updating once he has changed himself</h2>
      <p>
        When a change of Edward’s own is live, your checkout has commits the
        public project doesn’t, so updating is a merge:
      </p>
      <pre>
        <code>{`git pull --no-rebase
./setup.sh
bash frontend/deploy-build.sh
./restart.sh`}</code>
      </pre>
      <p>
        If git reports a conflict you would rather not resolve,{" "}
        <code>git merge --abort</code> puts things back. Commit your own edits
        too: he refuses to go live over uncommitted ones.
      </p>

      <h2>Rolling back</h2>
      <p>
        Going back needs the October database, and loses what was written
        since the upgrade. <a href={`${UPGRADING}#rolling-back`}>The commands</a>{" "}
        stop him, restore the dump from step 1, and check out the October
        code.
      </p>

      <h2 id="from-march">From the March 2026 release</h2>
      <p>
        Go by way of October. Its own guide covers what changed since March,
        and 2.0 has not been tried on a March database directly.
      </p>
      <pre>
        <code>git fetch && git checkout 1033c7a        # the last October 2026 commit</code>
      </pre>
      <p>
        Follow{" "}
        <a href="https://github.com/ben4mn/meet-edward/blob/1033c7a/docs/UPGRADING.md">
          its upgrade guide
        </a>{" "}
        until Edward runs and you can sign in. Then{" "}
        <code>git checkout main</code> and start this page from the top.
      </p>
    </DocsContent>
  );
}
