import type { Metadata } from "next";
import { DocsContent } from "../../../components/docs/DocsContent";
import { GITHUB_BLOB } from "../../../lib/docsNav";

export const metadata: Metadata = {
  title: "Memory — Edward Docs",
  description:
    "How Edward remembers: hybrid vector and keyword search over pgvector, provenance on every memory (who said it, about whom, how sure), extraction after each turn, weekly upkeep that never deletes, contradiction questions, documents and a verified forget.",
  alternates: { canonical: "/docs/memory" },
  openGraph: {
    title: "Memory — Edward Docs",
    description:
      "Hybrid retrieval, provenance on every memory, upkeep that never deletes, and a verified forget.",
    url: "/docs/memory",
  },
};

export default function MemoryPage() {
  return (
    <DocsContent slug="memory">
      <h1>Memory</h1>
      <p className="subtitle">
        What he remembers, where he heard it, and who may change it.
      </p>

      <h2>The store</h2>
      <p>
        Every memory is a row in your PostgreSQL database with an embedding
        from a small local model (<code>all-MiniLM-L6-v2</code>, 384
        dimensions, run on your Mac). Retrieval blends{" "}
        <strong>70 % vector similarity</strong> (pgvector) with{" "}
        <strong>30 % BM25 keyword matching</strong>: the first finds “dog”
        when you asked about pets, the second finds “Biscuit” when you named
        her.
      </p>
      <p>A memory has a type:</p>
      <table>
        <thead>
          <tr>
            <th>Type</th>
            <th>Example</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><code>fact</code></td>
            <td>“Biscuit is a beagle, born in 2019”</td>
          </tr>
          <tr>
            <td><code>preference</code></td>
            <td>“Prefers window seats”</td>
          </tr>
          <tr>
            <td><code>context</code></td>
            <td>“Is in Springfield until Friday”</td>
          </tr>
          <tr>
            <td><code>instruction</code></td>
            <td>“Don’t reply in the family chat without asking”</td>
          </tr>
          <tr>
            <td><code>intention</code></td>
            <td>Something Edward decided to do or watch, until it is closed</td>
          </tr>
        </tbody>
      </table>

      <h2>Provenance: where he heard it</h2>
      <p>
        Every row also records where it came from, so he can tell what you
        said from what he read or concluded:
      </p>
      <ul>
        <li>
          <strong>Origin</strong>: <code>heard</code> (you said it),{" "}
          <code>read</code> (he read it in a message, a page or a screen),{" "}
          <code>thought</code> (he concluded or decided it) or{" "}
          <code>did</code> (an action and its outcome).
        </li>
        <li>
          <strong>About</strong>: you, a contact, Edward himself, or the
          world.
        </li>
        <li>
          <strong>How long it holds</strong>: timeless, evolving or temporary.
        </li>
        <li>
          <strong>Source</strong>: the conversation, turn, message or page it
          came from.
        </li>
      </ul>
      <p>
        Ask “how do you know that?” and he answers from that record, and only
        from it. Settings → Memories shows the same record for every row. When two
        memories compete, the newer one wins, and what you said outranks what
        he concluded.
      </p>

      <h2>Only your words are yours</h2>
      <p>
        A memory counts as something you said only when it came from your own
        turn: your chat, your voice, the widget, Alexa, your self-chat, or
        your own words in an <code>@Edward</code> ping. A wake, a scheduled
        reminder, someone else’s message or the household hub’s voice can’t
        write a memory as yours. And only you can change or forget what you
        said: from a turn that isn’t yours, his memory tools refuse to touch
        it. An instruction you want kept for good can be pinned as confirmed,
        and nothing retires or rewrites a pin.
      </p>
      <p>
        <strong>Standing instructions</strong> are your own instructions
        about yourself. They ride along in every wake, ahead of everything
        else.
      </p>

      <h2>Every change can be undone</h2>
      <p>
        When a memory’s words change, or a page he keeps, the old version is
        kept too, whoever made the change. Say “undo that” and he puts it
        back. Correct him (“that number is Parker’s, not Rowan’s”) and the
        rows that had it wrong retire.
      </p>

      <h2>After each turn</h2>
      <ul>
        <li>
          <strong>Extraction.</strong> A small model (the{" "}
          <code>background</code> route, Haiku 5.5) reads the turn and files
          what is worth keeping, with its type and source. It won’t fold a
          one-off (“oat milk this week”) into a lasting statement (“likes oat
          milk”).
        </li>
        <li>
          <strong>Promises.</strong> What somebody owes (you, Edward or
          someone else) is kept in a ledger of its own, with a date and where
          it was said.
        </li>
        <li>
          <strong>Reflection</strong> looks for related memories in the
          background and hands them to the next turn.
        </li>
        <li>
          <strong>Search tags</strong> make the conversation findable later.
        </li>
      </ul>
      <p>
        Before a turn, <strong>deep retrieval</strong> turns a hard question
        into several searches, and memories linked to the people you mention
        come along too.
      </p>

      <h2>Horizons</h2>
      <p>
        Some things are meant to lapse. A one-off preference (“no onions in
        tonight’s order”) or a temporary instruction gets a 30-day horizon.
        Telling him a taste is lasting takes the horizon off.
      </p>

      <h2>He sleeps on it</h2>
      <p>
        Memory has one upkeep job, and it runs at night:
      </p>
      <ul>
        <li>
          <strong>The tidy.</strong> He rereads what was written down lately,
          with the older rows closest to it, and keeps, fixes, merges or
          retires each one. An order that became nine rows becomes one. He may
          reword anything, yours included, because nothing is deleted and one
          command undoes the whole night.
        </li>
        <li>
          <strong>Two pages.</strong> He rewrites <code>Edward: state</code>{" "}
          (what he is doing and watching) and a page about you: home, people,
          work, standing preferences. Money, health, accounts and security
          stay off it. Every turn of yours starts from both.
        </li>
        <li>
          <strong>Decay</strong>, on Sundays, retires what is past its horizon
          by stamping an end date. It never deletes, and it holds what you
          said, pins, anything sensitive (pets, health, family, money, someone
          in distress, and the names in <code>EDWARD_SENSITIVE_NAMES</code>),
          who people are, and whatever was used in the last 30 days.
        </li>
      </ul>

      <h2>Documents</h2>
      <p>
        Beside memories he keeps whole documents: recipes, notes, lists,
        reference pages, and his own pages. Documents are searched the same way, and their
        titles come up in conversation when relevant. Browse them in Settings →
        Documents.
      </p>

      <h2>Forgetting</h2>
      <p>
        Ask him to forget something and he first shows the plan: the memories
        that match (whole words, linked entities, close meanings) and what
        hangs off them. He deletes exactly that plan, checks, and logs only
        the counts. Only you can ask, in your own conversation, and you can’t
        forget yourself (that would take the whole store). Settings → Memories
        has a “Forget…” sheet that does the same.
      </p>

      

      <hr />
      <p>
        The long form, with the reasons behind each rule, is{" "}
        <a href={`${GITHUB_BLOB}/docs/architecture/memory.md`}>memory.md</a>.
      </p>
    </DocsContent>
  );
}
