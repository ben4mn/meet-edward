import { Player } from "./Player";

const CLIPS: [file: string, title: string, says: string, length: string, height?: number][] = [
  ["my-ai-has-a-cold", "My AI has a cold", "He’s fine. He’s clay. It happens.", "8 seconds"],
  ["his-week", "His week", "Nobody tells him what to be.", "15 seconds"],
  ["one-more-episode", "One more episode", "I asked him to be mean about it.", "23 seconds"],
  ["what-i-said-in-march", "What I said in March", "I mentioned it once.", "44 seconds"],
  ["out-of-the-terminal", "Out of the terminal", "Run one script and he moves in.", "15 seconds", 1350],
  ["promo", "All of it, quickly", "And he remembers the tulips.", "14 seconds"],
];

export function Clips() {
  return (
    <section className="clips" id="clips">
      <h2>He has range.</h2>
      <ul tabIndex={0} aria-label="Short clips of Edward; scroll sideways">
        {CLIPS.map(([file, title, says, length, height = 1920]) => (
          <li key={file}>
            <Player src={`/video/clips/${file}.mp4`} poster={`/video/clips/${file}.jpg`} title={title} length={length} width={1080} height={height} />
            <h3>{title}</h3>
            <p>{says}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
