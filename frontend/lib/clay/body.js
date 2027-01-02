// Edward on a page of his own: the Mac and iPhone apps load it in a clear web view, and his `screen` tool draws a shape
// with it before he wears one. scripts/clay/body.cjs packs this, the figure and the engine into one file with nothing to
// fetch (public/edward/body.html, copied into both apps).
//
// The page answers to `edward`: set(name, value) · fire(name) · wear(shape) · face(feeling) · play() · pause() · picture(shape, face).
// It tells the app what happens through webkit's `edward` message: {ready} | {error} | {outline}. Until the clay is
// pressed, and for good where 3D can't run, he is the still of his mood (STILLS, packed in): never a gap, never a lie.
import { Clay } from "./engine.js";
import { ClayFigure } from "./figure.js";
import { MOODS } from "./pebble.js";

const tell = (message) => window.webkit?.messageHandlers?.edward?.postMessage(message);
const query = new URLSearchParams(location.hash.slice(1));
const num = (name, or) => Number(query.get(name)) || or;

let figure = null;
let still = null;
let broken = false;
let mood = "idle";
const show = () => {
  const src = window.STILLS?.[mood];
  if (!src) return;
  if (!still) {
    still = new Image();
    document.body.append(still);
  }
  still.src = src;
};
/** 3D can't run, or stopped: the still from here on. */
const failed = (error) => {
  broken = true;
  figure = null;
  document.querySelector("canvas")?.remove();
  show();
  tell({ error: String(error) });
};
/** The moving one, made the first time he is asked for; null where he can't be. */
const live = () => {
  if (figure || broken) return figure;
  const canvas = document.createElement("canvas");
  document.body.append(canvas);
  canvas.addEventListener("webglcontextlost", () => failed("the picture was lost"));
  try {
    figure = new ClayFigure(canvas, { detail: num("detail", 76), fps: num("fps", 0), calm: num("calm", 0), ground: { walk: num("walk", 0), run: num("run", 0) } });
    figure.onError = failed;
  } catch (error) {
    failed(error);
  }
  return figure;
};

/** What he looks like in a shape, before anyone else sees it: big, a moment later, and as small as a chat shows him. */
function picture(shape, face) {
  const notes = [];
  const sheet = document.createElement("canvas");
  sheet.width = 900;
  sheet.height = 420;
  const g = sheet.getContext("2d");
  g.fillStyle = "#e9edf0";
  g.fillRect(0, 0, 900, 420);
  g.fillStyle = "#15181c";
  g.fillRect(780, 0, 120, 420);
  g.imageSmoothingQuality = "high";
  const canvas = document.createElement("canvas");
  canvas.width = 780;
  canvas.height = 823;
  canvas.style.cssText = "position:fixed;left:0;top:0;width:390px;height:412px";
  document.body.append(canvas);
  const f = new ClayFigure(canvas, { detail: 96, scale: 2 });
  if (shape) notes.push(...f.wear(shape));
  f.setFace(face);
  const at = (seconds) => {
    for (let i = 0; i < seconds * 60; i++) f.step(1 / 60);
    f.lump.bl = 1;
    f.draw();
  };
  const put = (x, y, w) => g.drawImage(canvas, 70, 60, 640, 640, x, y, w, w); // the box without its empty edges
  at(3);
  put(0, 15, 390);
  put(808, 60, 64);
  at(1.1);
  put(390, 15, 390);
  put(824, 180, 32);
  f.destroy();
  canvas.remove();
  return { image: sheet.toDataURL("image/png"), notes, name: f.shape?.name || null };
}

window.edward = {
  set(name, value) {
    if (name === "mood") {
      mood = MOODS[value] || (MOODS.includes(value) ? value : "idle");
      if (still) show();
    }
    live()?.setInput(name, value);
  },
  fire: (name) => live()?.fire(name),
  wear(shape) {
    if (!live()) return [];
    const notes = figure.wear(shape || null);
    const box = figure.outline();
    if (box) tell({ outline: box });
    return notes;
  },
  face: (spec) => live()?.setFace(spec),
  play: () => live()?.play(),
  pause: () => live()?.pause(),
  picture,
};
window.Clay = Clay;

if (query.has("live")) {
  show();
  // Let the still reach the screen before the clay is pressed.
  setTimeout(() => {
    try {
      live()?.settle(0.6);
      if (figure) still?.remove();
      if (figure) still = null;
    } catch (error) {
      failed(error);
    }
    tell({ ready: true });
  }, 30);
}
