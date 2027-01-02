import { Player } from "./Player";

// The launch film: 1920 × 1080, music and sound effects, no speech.
export function Film() {
  return (
    <section className="film" id="film" aria-label="The film">
      <Player src="/video/site-film.mp4" poster="/video/site-film-poster.jpg" captions="/video/site-film.vtt" title="Meet Edward, the film" length="56 seconds" width={1920} height={1080} />
    </section>
  );
}
