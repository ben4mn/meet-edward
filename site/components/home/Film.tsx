import { existsSync } from "node:fs";
import { join } from "node:path";

// The launch film. 1920 × 1080, music and sound effects, no speech. It shows once its file is in public/video.
const there = existsSync(join(process.cwd(), "public/video/site-film.mp4"));

export function Film() {
  if (!there) return null;
  return (
    <section className="film" id="film" aria-label="The film">
      <video controls playsInline preload="none" poster="/video/site-film-poster.jpg" width={1920} height={1080}>
        <source src="/video/site-film.mp4" type="video/mp4" />
        <track kind="captions" src="/video/site-film.vtt" srcLang="en" label="English" />
      </video>
    </section>
  );
}
