// Edward as clay. A shape is a short list of simple lumps; one shader melts them into a single body,
// and every change of shape is the same lumps being pulled somewhere else. Nothing here knows what a "plane" is.
import { faceOf, fitFace } from "./faces.js";

export const Clay = (() => {
  const RIG = 60; // a body with a skeleton is only ever pressed, never sent to the shader
  const MAX = 48,
    TAU = Math.PI * 2,
    D = Math.PI / 180;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v)),
    lerp = (a, b, t) => a + (b - a) * t,
    ease = (t) => {
      t = clamp(t, 0, 1);
      return t * t * (3 - 2 * t);
    };
  const COLORS = {
    clay: "#f2e7d5",
    shade: "#c9b796",
    light: "#43cf86",
    ink: "#1b2425",
    amber: "#f3a63c",
    red: "#e0563f",
    blue: "#4b8fd6",
    yellow: "#f2c53d",
    green: "#4fa66b",
    brown: "#8d5a3c",
    pink: "#f0a3a0",
    white: "#fffaf0",
    grey: "#9aa3a5",
    orange: "#ec8437",
    purple: "#8a72c4",
  };
  const add = (a, b) => a.map((v, i) => v + b[i]),
    sub = (a, b) => a.map((v, i) => v - b[i]),
    mul = (a, k) => a.map((v) => v * k),
    len = (a) => Math.hypot(...a),
    norm = (a) => {
      const l = len(a) || 1;
      return a.map((v) => v / l);
    };
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
    dot = (a, b) => a.reduce((s, v, i) => s + v * b[i], 0);
  // quaternions [x,y,z,w]
  const qm = (a, b) => [
    a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
    a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
    a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
    a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2],
  ];
  const qa = (ax, deg) => {
    const s = Math.sin((deg * D) / 2);
    return [ax[0] * s, ax[1] * s, ax[2] * s, Math.cos((deg * D) / 2)];
  };
  const qr = (q, v) => {
    const u = [q[0], q[1], q[2]],
      t = mul(cross(u, v), 2);
    return add(add(v, mul(t, q[3])), cross(u, t));
  };
  const qi = (q) => [-q[0], -q[1], -q[2], q[3]];
  const X = [1, 0, 0],
    Y = [0, 1, 0],
    Z = [0, 0, 1],
    AX = { x: X, y: Y, z: Z };
  const euler = (t) => qm(qa(Z, t[2]), qm(qa(Y, t[1]), qa(X, t[0])));
  const between = (a, b) => {
    const c = cross(a, b),
      w = 1 + dot(a, b);
    return w < 1e-4 ? [1, 0, 0, 0] : norm([...c, w]);
  };

  const frameQ = (x, y, z) => {
    const m = [x, y, z],
      t = x[0] + y[1] + z[2];
    if (t > 0) {
      const w = Math.sqrt(1 + t) / 2;
      return [(y[2] - z[1]) / (4 * w), (z[0] - x[2]) / (4 * w), (x[1] - y[0]) / (4 * w), w];
    }
    const i = x[0] > y[1] && x[0] > z[2] ? 0 : y[1] > z[2] ? 1 : 2,
      j = (i + 1) % 3,
      k = (i + 2) % 3,
      s = Math.sqrt(1 + m[i][i] - m[j][j] - m[k][k]) * 2,
      q = [0, 0, 0, 0];
    q[i] = s / 4;
    q[j] = (m[i][j] + m[j][i]) / s;
    q[k] = (m[i][k] + m[k][i]) / s;
    q[3] = (m[j][k] - m[k][j]) / s;
    return q;
  };
  /* ---------- reading a shape: forgiving on purpose, because nobody checks what he writes ---------- */
  const num = (v, d) => (Number.isFinite(+v) && v !== null && v !== "" ? +v : d);
  const vec = (v, d, m = 6) =>
    Array.isArray(v) ? [0, 1, 2].map((i) => clamp(num(v[i], d[i]), -m, m)) : typeof v === "number" ? [v, v, v] : d.slice();
  const rgb = (c) => {
    const h = COLORS[c] || (/^#[0-9a-f]{6}$/i.test(c || "") ? c : COLORS.clay);
    return [1, 3, 5].map((i) => Math.pow(parseInt(h.slice(i, i + 2), 16) / 255, 2.2));
  };
  const arc = (h, bow) => {
    const s = bow < 0 ? -1 : 1,
      a = Math.max(0.004, Math.abs(bow)),
      R = (h * h + a * a) / (2 * a);
    return { s, R, cx: a - R, A: Math.asin(Math.min(1, h / R)) };
  };
  function part(o) {
    const p = {
      id: o.id ? String(o.id).slice(0, 30) : null,
      pos: vec(o.at, [0, 1, 0]),
      q: euler(vec(typeof o.turn === "number" ? [0, 0, o.turn] : o.turn, [0, 0, 0], 360)),
      b: [0, 0, 0],
      r: 0.2,
      r2: 0.2,
      box: 0,
      ring: 0,
      arc: 180,
      bow: 0,
      col: rgb(o.color),
      glow: o.color === "light" || o.color === "amber" ? 1 : 0,
      soft: clamp(num(o.soft, 0.09), 0.005, 0.5),
      cut: !!o.cut,
      taper: clamp(num(o.taper, 0), 0, 0.95),
      move: o.move && typeof o.move === "object" ? (Array.isArray(o.move) ? o.move : [o.move]) : [],
      pivot: null,
    };
    const kind = o.kind || (o.from ? "stick" : "ball");
    if (kind === "stick") {
      const a = vec(o.from, [0, 0, 0]),
        b = vec(o.to, [0, 1, 0]),
        t = Array.isArray(o.thick) ? o.thick : [o.thick, o.thick];
      p.pos = mul(add(a, b), 0.5);
      p.b = [0, Math.max(0.001, len(sub(b, a)) / 2), 0];
      p.q = between(Y, norm(sub(b, a)));
      p.r = clamp(num(t[0], 0.16) / 2, 0.008, 1.5);
      p.r2 = clamp(num(t[1], num(t[0], 0.16)) / 2, 0.008, 1.5);
      p.box = 1;
      p.pivot = a;
      if (Array.isArray(o.via)) {
        const y = norm(sub(b, a)),
          d = sub(vec(o.via, p.pos), p.pos),
          u = sub(d, mul(y, dot(d, y))),
          l = len(u);
        if (l > 0.004) {
          const x = mul(u, 1 / l);
          p.bow = Math.min(l, p.b[1] * 0.98);
          p.q = frameQ(x, y, cross(x, y));
        }
      }
    } else if (kind === "ring") {
      p.b = [clamp(num(Array.isArray(o.size) ? o.size[0] : o.size, 0.6) / 2, 0.03, 3), 0, 0];
      p.r = p.r2 = clamp(num(o.thick, 0.12) / 2, 0.01, 1);
      p.ring = 1;
      p.arc = clamp(num(o.arc, 360) / 2, 4, 180);
    } else {
      const s = vec(o.size, [0.5, 0.5, 0.5]).map((v) => Math.max(0.02, Math.abs(v)) / 2),
        m = Math.min(...s);
      if (kind === "slab") {
        p.r = p.r2 = Math.min(m * 0.999, clamp(num(o.round, m * 0.7), 0.01, 3));
        p.box = 1;
      } else p.r = p.r2 = m;
      p.b = s.map((v) => Math.max(0, v - p.r));
    }
    if (Array.isArray(o.q)) p.q = o.q.slice();
    // Which side of a stick is up, seen at one end of it. How it bends says nothing about that, and pressed skin that
    // went by the bend would wring itself round the stick when it bent another way.
    if (kind === "stick" && Array.isArray(o.up)) {
      const u = vec(o.up, [0, 0, 1]),
        g = arc(p.b[1], p.bow),
        t = (o.upAt === "from" ? -1 : 1) * g.A;
      p.roll = Math.atan2(dot(u, qr(p.q, Z)), dot(u, qr(p.q, X)) * Math.cos(t) + dot(u, qr(p.q, Y)) * Math.sin(t));
    }
    return p;
  }
  const flip = (p, k) => {
    const i = "xyz".indexOf(k),
      q = p.q.slice();
    for (let j = 0; j < 3; j++) if (j !== i) q[j] *= -1;
    const f = (v) => v && v.map((n, j) => (j === i ? -n : n));
    return {
      ...p,
      id: p.id && p.id + "~",
      bow: i === 0 ? -p.bow : p.bow,
      pos: f(p.pos),
      q,
      pivot: f(p.pivot),
      move: p.move.map((m) => ({ ...m, pivot: f(Array.isArray(m.pivot) ? vec(m.pivot, [0, 0, 0]) : null), flip: i })),
    };
  };
  // the reach of a part along each axis, near enough to frame it
  const reach = (p) => {
    if (p.ring) {
      const e = p.b[0] + p.r,
        n = qr(p.q, Z);
      return n.map((v) => e * Math.sqrt(Math.max(0, 1 - v * v)) + p.r * Math.abs(v));
    }
    const a = [X, Y, Z].map((x, i) => mul(qr(p.q, x), p.b[i]));
    return [0, 1, 2].map((i) =>
      p.box
        ? Math.abs(a[0][i]) +
          Math.abs(a[1][i]) +
          Math.abs(a[2][i]) +
          Math.max(p.r, p.r2) +
          Math.abs(p.bow) * Math.abs(qr(p.q, X)[i])
        : Math.hypot(...[X, Y, Z].map((x, j) => qr(p.q, x)[i] * (p.b[j] + p.r))),
    );
  };
  const dist = (P, p) => {
    // the shader's distance to one part, on the CPU: used to press his face onto the surface
    const v = qr(qi(P.q), sub(p, P.pos));
    if (P.ring) {
      let [x, y, z] = v;
      x = Math.abs(x);
      const s = Math.sin(P.arc * D),
        c = Math.cos(P.arc * D),
        k = c * x > s * y ? x * s + y * c : Math.hypot(x, y);
      return Math.sqrt(Math.max(0, x * x + y * y + z * z + P.b[0] ** 2 - 2 * P.b[0] * k)) - P.r;
    }
    if (P.box) {
      if (P.bow) v[0] -= P.bow * (1 - Math.min(1, (v[1] / P.b[1]) ** 2));
      const h = clamp(v[1] / (2 * P.b[1] + 1e-4) + 0.5, 0, 1),
        q = v.map((n, i) => Math.abs(n) - P.b[i]);
      return Math.hypot(...q.map((n) => Math.max(n, 0))) + Math.min(Math.max(...q), 0) - lerp(P.r, P.r2, h);
    }
    const R = P.b.map((n) => n + P.r),
      k0 = len(v.map((n, i) => n / R[i])),
      k1 = len(v.map((n, i) => n / R[i] / R[i]));
    return k1 < 1e-5 ? -Math.min(...R) : (k0 * (k0 - 1)) / k1;
  };
  function read(o) {
    if (typeof o === "string") o = JSON.parse(o);
    if (!o || !Array.isArray(o.parts) || !o.parts.length) throw Error("A shape needs parts.");
    const notes = [];
    let ps = [];
    for (const x of o.parts) {
      if (!x || typeof x !== "object") continue;
      const p = part(x);
      ps.push(p);
      if (x.mirror && "xyz".includes(x.mirror)) ps.push(flip(p, x.mirror));
    }
    if (ps.length > (o.raw ? RIG : MAX)) {
      notes.push(`${ps.length} parts, kept the first ${MAX}`);
      ps = ps.slice(0, MAX);
    }
    {
      const solid = ps.filter((p) => !p.cut),
        w = solid.map((p) => (p.r + len(p.b)) ** 2),
        W = w.reduce((x, y) => x + y, 0) || 1,
        c = [0, 1, 2].map((j) => solid.reduce((m, p, i) => m + p.pos[j] * w[i], 0) / W);
      for (const p of solid) {
        const d = sub(p.pos, c),
          l = len(d);
        if (l > 3 && p.r + len(p.b) < l * 0.4) {
          p.pos = add(c, mul(d, 1.5 / l));
          notes.push("one lump was far away, so I pulled it in");
        }
      }
    }
    const view = { turn: clamp(num(o.view?.turn, 0), -180, 180), tilt: clamp(num(o.view?.tilt, 8), -20, 60) };
    // frame it: as big as fits, standing on the ground unless it floats
    const vq = qm(qa(X, view.tilt), qa(Y, view.turn)),
      lo = [9, 9],
      hi = [-9, -9],
      real = ps.filter((p) => !p.cut);
    let base = 9;
    for (const p of real) {
      const e = reach({ ...p, q: qm(vq, p.q) }),
        c = qr(vq, p.pos);
      for (const i of [0, 1]) {
        lo[i] = Math.min(lo[i], c[i] - e[i]);
        hi[i] = Math.max(hi[i], c[i] + e[i]);
      }
      base = Math.min(base, p.pos[1] - reach(p)[1]);
    }
    const k = o.fit === false ? 1 : Math.min(2.05 / (hi[0] - lo[0]), 2.02 / (hi[1] - lo[1])),
      up = clamp(num(o.float, 0), 0, 0.6),
      mid = qr(qi(vq), [(lo[0] + hi[0]) / 2, 0, 0]),
      at = (v) => (o.raw ? v.slice(0, 3) : [(v[0] - mid[0]) * k, (v[1] - base) * k + up, (v[2] - mid[2]) * k]);
    for (const p of ps) {
      p.pos = at(p.pos);
      p.b = mul(p.b, k);
      p.r *= k;
      p.r2 *= k;
      p.bow *= k;
      p.soft *= Math.sqrt(k);
      if (p.pivot) p.pivot = at(p.pivot);
      p.move = p.move
        .slice(0, 3)
        .map((m) => ({
          do: m.do,
          axis: AX[m.axis] || (m.do === "bob" ? Y : Z),
          by:
            num(m.by, m.do === "bob" || m.do === "pulse" || m.do === "orbit" ? 0.08 : 15) *
            (m.flip !== undefined && ["swing", "spin"].includes(m.do) && "xyz".indexOf(m.axis || "z") !== m.flip ? -1 : 1) *
            (m.do === "bob" || m.do === "orbit" ? k : 1),
          every: clamp(num(m.every, 2), 0.12, 60),
          late: num(m.late, 0),
          pivot: Array.isArray(m.pivot) ? at(vec(m.pivot, [0, 0, 0])) : null,
        }));
    }
    // his face: he says roughly where, the clay finds the surface, and it always turns enough to be seen
    let f = o.face === false ? null : o.face || {},
      face = null;
    if (f) {
      const s = clamp(num(f.size, 0.55) * k, 0.16, 1.5),
        cam = qr(qi(vq), Z),
        body = real.filter((p) => !p.move.some((m) => m.do === "spin" || m.do === "orbit")),
        named = f.on ? real.filter((p) => p.id && [].concat(f.on).includes(p.id)) : [],
        pool = named.length ? named : body.length ? body : real;
      if (f.on && !named.length) notes.push(`no part is called ${[].concat(f.on).join(", ")}, so the face went on the body`);
      let dir = norm(vec(f.toward, cam));
      if (!f.free && dot(dir, cam) < 0.72) {
        dir = norm(add(mul(dir, 0.45), cam));
        if (dot(dir, cam) < 0.6) dir = cam;
      }
      let a = Array.isArray(f.at) ? at(vec(f.at, [0, 1, 0])) : pool.reduce((m, p) => (p.r > m.r ? p : m)).pos;
      const field = (q) => Math.min(...pool.map((p) => dist(p, q)));
      const press = (a) => {
        let p = add(a, mul(dir, 2.2));
        for (let i = 0; i < 70; i++) {
          const d = field(p);
          if (d < 0.004) return p;
          p = sub(p, mul(dir, Math.max(d * 0.8, 0.003)));
          if (dot(sub(p, a), dir) < -2) return null;
        }
        return p;
      };
      let hit = press(a);
      if (!hit) {
        notes.push("the face was off the body, so I moved it on");
        const n = pool.reduce((m, p) => (dist(p, a) < dist(m, a) ? p : m));
        hit = press(n.pos) || n.pos;
      }
      const flat = norm(cross(Math.abs(dir[1]) > 0.95 ? Z : Y, dir)),
        upv = cross(dir, flat); // frame: x right, y up, z out
      const M = [flat, upv, dir],
        tr = M[0][0] + M[1][1] + M[2][2];
      let q;
      if (tr > 0) {
        const w = Math.sqrt(1 + tr) / 2;
        q = [(M[1][2] - M[2][1]) / (4 * w), (M[2][0] - M[0][2]) / (4 * w), (M[0][1] - M[1][0]) / (4 * w), w];
      } else q = between(Z, dir);
      face = {
        pos: hit,
        q: qm(q, qa(Z, num(f.tilt, 0))),
        size: s,
        glass: f.style === "glass" ? 1 : 0,
        set: f.style === "set" ? 1 : 0,
        on: f.on || null,
      };
    }
    const path = (Array.isArray(o.path) ? o.path : [])
      .filter(Array.isArray)
      .slice(0, 12)
      .map((p) => [
        Math.max(0, num(p[0], 0)),
        clamp(num(p[1], 0), -0.5, 0.5),
        clamp(num(p[2], 0), -0.1, 0.6),
        clamp(num(p[3], 0), -360, 360),
      ])
      .sort((a, b) => a[0] - b[0]);
    return {
      name: String(o.name || "something").slice(0, 40),
      parts: ps,
      face,
      view,
      path,
      mood: MOOD[o.mood] ? o.mood : "idle",
      finish: finish(o.finish),
      keep: !!o.keep,
      notes,
      size: o.rig ? 0 : JSON.stringify(o).length,
      // half his width, his height, and how far his front edge comes below the ground line, as he is seen
      box: [((hi[0] - lo[0]) / 2) * k, (hi[1] - lo[1]) * k + up, o.raw ? 0 : Math.max(0, (qr(vq, [mid[0], base, mid[2]])[1] - lo[1]) * k - up * Math.cos(view.tilt * D))],
      rig: o.rig || null,
    };
  }
  // eyes: width, height, bend (+ smiles), gap; mouth: width, curve, open; where he looks
  // The face's 31 numbers (faces.js PARTS): a worn shape has the same feelings as he does.
  const MOOD = Object.fromEntries(
    Object.entries({ idle: "calm", think: "thinking", listen: "listening", want: "attention", happy: "happy", sleep: "asleep", work: "focus", wonder: "surprised" }).map(([k, v]) => [k, faceOf(v)]),
  );
  // How each part of it gets there: [stiffness, damping]. Brows lead, eyes pop a little, the mouth comes after, cheeks colour slowly.
  const EYE = [230, 23], LID = [250, 28], BROW = [290, 22], MOUTH = [165, 19], SLOW = [16, 8];
  const QUICK = [...new Array(9).fill([90, 15]), EYE, EYE, EYE, EYE, MOUTH, MOUTH, MOUTH, LID, LID, LID, LID, LID, LID, LID, LID, BROW, BROW, BROW, BROW, LID, MOUTH, MOUTH, MOUTH, SLOW, SLOW, LID, LID, MOUTH, EYE, EYE, EYE];
  /** The face as the shader takes it. `shut` is a blink. */
  function showFace(g, U, f, look, glass, shut, view) {
    const [a, b] = view.map((v) => v * D);
    const seen = qr(qi(f.slice(3, 7)), [-Math.sin(a) * Math.cos(b), Math.sin(b), Math.cos(a) * Math.cos(b)]); // from his head to whoever looks
    g.uniform4f(U.E1, Math.max(0.02, f[9]), Math.max(0.012, f[10] * (1 - shut * 0.92)), f[11] * 1.6, f[12]);
    const [dx, dy, size] = fitFace(f.slice(9, 40), look, glass, seen); // all of it stays on his visor
    g.uniform4f(U.E2, dx, dy, shut, glass);
    g.uniform4f(U.E3, Math.max(0.02, f[13]), f[14] * 0.9, Math.max(0, f[15]), size);
    g.uniform4fv(U["X[0]"], f.slice(16, 40));
  }
  // what he is made of: thumbed, shine, see-through, metal. A name, or his own mix.
  const FINISH = {
    clay: [1, 0.12, 0, 0],
    smooth: [0, 0.45, 0, 0],
    glazed: [0.25, 1, 0, 0],
    jelly: [0, 0.9, 1, 0],
    metal: [0, 0.8, 0, 1],
    hammered: [0.8, 0.7, 0, 1],
  };
  const finish = (f) => (Array.isArray(f) ? [0, 1, 2, 3].map((i) => clamp(num(f[i], 0), 0, 1)) : FINISH[f] || null);
  const LOOK = { think: [0.5, 0.7], work: [0.15, -0.55], sleep: [0, -0.3] };

  /* ---------- the living lump ---------- */
  const KEYS = ["pos", "q", "b", "col"],
    NUMS = ["r", "r2", "box", "ring", "arc", "glow", "soft", "bow"];
  const flatten = (p) => [...p.pos, ...p.q, ...p.b, ...p.col, ...NUMS.map((k) => p[k])]; // 3+4+3+3+8 = 21
  class Lump {
    constructor(shape) {
      this.s = [];
      this.t = Math.random() * 20;
      this.age = 9;
      this.melt = 0;
      this.face = null;
      this.fv = new Array(40).fill(0);
      this.view = [0, 8];
      this.vv = [0, 0];
      this.whole = [0, 0, 0];
      this.sq = 1;
      this.sv = 0;
      this.pull = [0, 0, 0];
      this.pv = [0, 0, 0];
      this.grab = [0, 1, 0];
      this.held = null;
      this.look = [0, 0];
      this.gaze = null;
      this.bl = 0;
      this.nb = 3;
      this.base = FINISH.clay;
      this.fin = this.base.slice();
      this.inset = shape.face && (shape.face.style === "set" || shape.face.set) ? 1 : 0;
      this.on = null;
      this.boil = 0;
      this.fps = 0;
      this.owed = 0;
      this.go(shape, true);
    }
    go(shape, now) {
      if (shape.rig && this.shape && this.shape.rig && this.shape.rig.kind === shape.rig.kind && !now) {
        this.shape.rig.set(shape.act || shape.mood);
        this.shape.mood = shape.mood;
        this.feel(shape.mood);
        return this.shape;
      }
      const S = shape.parts ? (shape.parts[0]?.pos ? shape : read(shape)) : read(shape),
        same = this.shape && (this.shape.keep || S.keep) && this.shape.name === S.name,
        old = this.s;
      for (const o of old) {
        const p = this.posed(o);
        o.v.splice(0, 7, ...p);
        o.on = 0;
      } // whatever he was doing, start from exactly there
      const next = [],
        free = new Set(old);
      const cost = (o, p) =>
        (o.id && o.id === p.id && same ? -9 : 0) +
        (o.p.cut !== p.cut ? 50 : 0) +
        len(sub(o.v.slice(0, 3), p.pos)) +
        0.8 * len(sub(o.v.slice(7, 10), p.b)) +
        Math.abs(o.v[13] - p.r) +
        0.5 * len(sub(o.v.slice(10, 13), p.col));
      const pairs = [];
      S.parts.forEach((p, i) => {
        for (const o of old) {
          const c = cost(o, p);
          if (c < 40) pairs.push([c, i, o]);
        }
      });
      pairs.sort((a, b) => a[0] - b[0]);
      for (const [, i, o] of pairs)
        if (!next[i] && free.has(o)) {
          next[i] = o;
          free.delete(o);
        }
      const order = S.parts.map((p, i) => i).sort((a, b) => S.parts[b].r - S.parts[a].r);
      S.parts.forEach((p, i) => {
        let o = next[i];
        if (!o) {
          // pinched off the nearest clay he already has
          const src = next
              .filter(Boolean)
              .concat([...free])
              .filter((x) => x.p.cut === p.cut)
              .reduce((m, x) => (!m || len(sub(x.v.slice(0, 3), p.pos)) < len(sub(m.v.slice(0, 3), p.pos)) ? x : m), null),
            v = flatten(p);
          if (src) {
            for (let j = 0; j < 3; j++) v[j] = src.v[j];
            for (let j = 7; j < 10; j++) v[j] = src.v[j] * 0.3;
            for (let j = 10; j < 13; j++) v[j] = src.v[j];
            v[13] = v[14] = Math.min(p.r, src.v[13] * 0.6);
          }
          if (p.cut) v[13] = v[14] = 0.001;
          o = { v, d: new Array(21).fill(0) };
          next[i] = o;
        }
        o.p = p;
        o.id = p.id;
        o.to = flatten(p);
        if (dot(o.v.slice(3, 7), o.to.slice(3, 7)) < 0) for (let j = 3; j < 7; j++) o.to[j] *= -1;
        o.wait = now || same ? 0 : 0.06 + (0.26 * order.indexOf(i)) / order.length;
        o.dead = false;
        if (now) {
          o.v = o.to.slice();
          o.d.fill(0);
          o.on = 1;
        }
      });
      for (const o of free) {
        const n = next.reduce((m, x) =>
          len(sub(x.to.slice(0, 3), o.v.slice(0, 3))) < len(sub(m.to.slice(0, 3), o.v.slice(0, 3))) ? x : m,
        );
        o.dead = true;
        o.to = o.v.slice();
        for (let j = 0; j < 3; j++) o.to[j] = n.to[j];
        for (let j = 7; j < 10; j++) o.to[j] = 0;
        o.to[13] = o.to[14] = 0.001;
        o.wait = 0;
        o.p = { ...o.p, move: [] };
        if (!now && next.length < MAX) next.push(o);
      }
      this.s = next.slice(0, shape.rig ? RIG : MAX);
      this.fresh = !now && !same;
      this.swap = !!(this.shape && this.shape.face?.set) !== !!S.face?.set; // from a visor to a drawn face: it goes under and comes back
      if (!now) this.age = 0;
      if (this.fresh) this.sv -= 1.5;
      this.shape = S;
      this.mood = S.mood;
      const f = S.face || { pos: [0, 1, 0], q: [0, 0, 0, 1], size: 0, glass: 0 };
      this.ft = [...f.pos, ...f.q, f.size, f.glass, ...MOOD[this.mood]];
      if (this.face && dot(this.face.slice(3, 7), f.q) < 0) for (let j = 3; j < 7; j++) this.ft[j] *= -1;
      if (!this.face || now) {
        this.face = this.ft.slice();
        this.view = [S.view.turn, S.view.tilt];
        this.fin = (S.finish || this.base).slice();
      }
      return S;
    }
    feel(m) {
      if (!MOOD[m]) return;
      this.mood = m;
      MOOD[m].forEach((v, i) => (this.ft[9 + i] = v));
    }
    posed(o) {
      // where a part is, with its own movement on top
      let pos = o.v.slice(0, 3),
        q = o.v.slice(3, 7);
      if (o.on > 0.001)
        for (const m of o.p.move) {
          const c = this.t / m.every + m.late,
            w = Math.sin(c * TAU) * o.on;
          if (m.do === "spin" || m.do === "swing") {
            const r = qa(m.axis, m.do === "spin" ? (c % 1) * 360 * Math.sign(m.by || 1) * o.on : w * m.by),
              pv = m.pivot || o.p.pivot || pos;
            pos = add(pv, qr(r, sub(pos, pv)));
            q = qm(r, q);
          } else if (m.do === "bob") pos = add(pos, mul(m.axis, w * m.by));
          else if (m.do === "orbit") {
            const e = m.axis === X ? [Y, Z] : m.axis === Y ? [Z, X] : [X, Y];
            pos = add(pos, add(mul(e[0], Math.cos(c * TAU) * m.by * o.on), mul(e[1], w * m.by)));
          }
        }
      return [...pos, ...q];
    }
    made(f) {
      this.base = finish(f) || FINISH.clay;
    }
    // true when there is something new to draw. With fps set he moves like stop motion: held poses, that many a second
    step(dt) {
      if (!this.fps) {
        this.boil = 0;
        this.move(Math.min(dt, 0.05));
        return true;
      }
      this.owed += Math.min(dt, 0.2);
      if (this.owed < 1 / this.fps) return false;
      const n = Math.floor(this.owed * this.fps);
      this.owed -= n / this.fps;
      this.boil = (this.boil + 1) % 3;
      this.move(n / this.fps);
      return true;
    }
    move(dt) {
      const rig = this.shape.rig;
      if (rig) {
        const S = read(rig.at(this.t, dt)),
          a = this.fresh ? ease((this.age - 0.9) / 0.7) : 1;
        S.parts.forEach((q, i) => {
          const o = this.s[i];
          if (!o || o.dead) return;
          const to = flatten(q);
          if (dot(o.v.slice(3, 7), to.slice(3, 7)) < 0) for (let j = 3; j < 7; j++) to[j] *= -1;
          o.to = to;
          o.p = q;
          if (a > 0)
            for (let j = 0; j < 21; j++) {
              o.v[j] = lerp(o.v[j], to[j], a);
              o.d[j] *= 1 - a;
            }
        });
        const f = S.face,
          q = dot(this.face.slice(3, 7), f.q) < 0 ? f.q.map((v) => -v) : f.q;
        this.ft.splice(0, 8, ...f.pos, ...q, f.size);
        if (a > 0)
          for (let j = 0; j < 8; j++) {
            this.face[j] = lerp(this.face[j], this.ft[j], a);
            this.fv[j] *= 1 - a;
          }
        this.shape.view = S.view;
        this.wt = rig.whole;
        if (rig.look)
          rig.look.forEach((v, i) => {
            this.ft[9 + i] = v;
          });
        // He picked something up or put it down. `fresh` lasts after he melts back into himself, so it can't be what decides:
        // from 0.9 s on (ClayFigure.press) he is drawn from his skin, which needs a lump here for each of its own.
        if (S.parts.length !== this.s.filter((o) => !o.dead).length && (!this.fresh || this.age >= 0.8))
          this.s = S.parts.map((p) => ({
            v: flatten(p),
            d: new Array(21).fill(0),
            to: flatten(p),
            p,
            id: p.id,
            on: 1,
            wait: 0,
            dead: false,
          }));
      } else this.wt = null;
      const ft = this.shape.finish || this.base,
        fk = 1 - Math.exp(-dt * 5);
      this.fin = this.fin.map((v, i) => v + (ft[i] - v) * fk);
      this.t += dt;
      this.age += dt;
      const n = Math.ceil(dt / 0.012),
        h = dt / n,
        A = this.age,
        big = this.fresh ? 1 : 0;
      this.melt = big * ease(A / 0.16) * (1 - ease((A - 0.38) / 0.75));
      for (let z = 0; z < n; z++) {
        for (const o of this.s) {
          const live = A > o.wait;
          for (let j = 0; j < 21; j++) {
            let to = live ? o.to[j] : o.v[j];
            if (big && A < 0.36) {
              if (j < 3)
                to = lerp(o.v[j] * (j === 1 ? 1 : 0.35) + (j === 1 ? (0.62 - o.v[1]) * 0.7 : 0), o.to[j], o.dead ? 0 : 0.15);
              else if (j >= 7 && j < 10) to = o.v[j] * 0.5;
              else if (j === 13 || j === 14)
                to = Math.max(o.v[j], Math.min(0.3, o.to[j] * 0.5 + 0.12)) * (o.p.cut ? 0 : o.dead ? 0.75 : 1);
              else to = j >= 10 && j < 13 ? lerp(o.v[j], o.to[j], 0.5) : o.v[j];
            }
            const k = j < 3 ? 92 : j < 7 ? 80 : 110,
              c = j < 3 ? 12.2 : j < 7 ? 13 : j < 10 || j === 13 || j === 14 ? 15 : 21;
            o.d[j] += ((to - o.v[j]) * k - o.d[j] * c) * h;
            o.v[j] += o.d[j] * h;
          }
          const l = Math.hypot(o.v[3], o.v[4], o.v[5], o.v[6]) || 1;
          for (let j = 3; j < 7; j++) o.v[j] /= l;
        }
        const on = big && A < 1.1 && this.ft[7] > 0 && z === 0 ? this.surface() : null;
        if (on) this.ride = on;
        else if (A >= 1.1 || !big) this.ride = null;
        const rw = this.ride ? 1 - ease((A - 0.55) / 0.5) : 0;
        for (let j = 0; j < 40; j++) {
          const [k, c] = QUICK[j];
          this.fv[j] +=
            (((j < 3 && rw ? lerp(this.ft[j], this.ride[j], rw) : this.ft[j]) - this.face[j]) * (j < 3 && rw ? 420 : k) -
              this.fv[j] * (j < 3 && rw ? 38 : c)) *
            h;
          this.face[j] += this.fv[j] * h;
        }
        const vt = [this.shape.view.turn, this.shape.view.tilt];
        for (const j of [0, 1]) {
          this.vv[j] += ((vt[j] - this.view[j]) * 40 - this.vv[j] * 11) * h;
          this.view[j] += this.vv[j] * h;
        }
        this.sv += ((1 - this.sq) * 150 - this.sv * 11) * h;
        this.sq += this.sv * h;
        for (const j of [0, 1, 2]) {
          const to = this.held ? this.held[j] : 0;
          this.pv[j] += ((to - this.pull[j]) * (this.held ? 260 : 170) - this.pv[j] * (this.held ? 30 : 9)) * h;
          this.pull[j] += this.pv[j] * h;
        }
      }
      const fl = Math.hypot(...this.face.slice(3, 7)) || 1;
      for (let j = 3; j < 7; j++) this.face[j] /= fl;
      for (const o of this.s) o.on = o.dead ? 0 : Math.min(1, (o.on || 0) + (A > 0.75 || !big ? dt * 1.6 : 0));
      this.s = this.s.filter((o) => !(o.dead && o.v[13] < 0.012 && A > 0.5));
      const PA = this.shape.path;
      let W = [0, 0, 0];
      if (PA.length > 1) {
        const L = PA[PA.length - 1][0] || 1,
          t = this.t % L;
        let i = 0;
        while (i < PA.length - 2 && PA[i + 1][0] <= t) i++;
        const u = ease((t - PA[i][0]) / Math.max(0.05, PA[i + 1][0] - PA[i][0]));
        W = [1, 2, 3].map((j) => lerp(PA[i][j], PA[i + 1][j], u));
      }
      const e = 1 - Math.exp(-dt * (A < 1 ? 3 : 9));
      if (this.wt) {
        W = this.wt;
        if (!this.fresh || this.age > 1.4) this.whole = W.slice();
      }
      this.whole = this.whole.map((v, j) => {
        let d = W[j] - v;
        if (j === 2) d = ((d + 540) % 360) - 180;
        return v + d * e;
      });
      const F0 = this.shape.face;
      if (F0 && F0.set) this.on = F0.on;
      this.inset += ((F0 && F0.set ? 1 : 0) - this.inset) * (1 - Math.exp(-dt * 7));
      this.bl += dt;
      if (this.bl > this.nb) {
        this.bl = 0;
        this.nb = 2.6 + Math.random() * 4;
        this.idle = Math.random() < 0.5 ? [Math.random() * 1.4 - 0.7, Math.random() * 0.8 - 0.4] : null;
      }
      const L = this.gaze || LOOK[this.mood] || this.idle || [0, 0],
        q = 1 - Math.exp(-dt * 7);
      this.look = this.look.map((v, i) => v + (L[i] - v) * q);
    }
    surface() {
      // the clay in front of him right now, where his face should be sitting
      const L = this.s
        .filter((o) => !o.p.cut && o.v[13] > 0.02)
        .map((o) => ({
          pos: o.v.slice(0, 3),
          q: o.v.slice(3, 7),
          b: o.v.slice(7, 10).map((v) => Math.max(0, v)),
          r: o.v[13],
          r2: Math.max(0.001, o.v[14]),
          bow: o.v[20],
          box: o.v[15] > 0.5,
          ring: o.v[16] > 0.5,
          arc: o.v[17],
        }));
      if (!L.length) return null;
      const n = L.map((p) => p.r ** 2),
        N = n.reduce((a, b) => a + b, 0),
        mid = [0, 1, 2].map((j) => L.reduce((a, p, i) => a + p.pos[j] * n[i], 0) / N),
        dir = norm(qr(this.ft.slice(3, 7), Z)),
        f = (p) => Math.min(...L.map((l) => dist(l, p))) - 0.02;
      const go = (a) => {
        let p = add(a, mul(dir, 1.8));
        for (let i = 0; i < 40; i++) {
          const d = f(p);
          if (d < 0.008) return p;
          p = sub(p, mul(dir, d * 0.9));
          if (dot(sub(p, a), dir) < -0.6) return null;
        }
        return p;
      };
      const want = this.ft.slice(0, 3);
      return go(want.map((v, j) => lerp(mid[j], v, 0.35))) || go(mid);
    }
    poke() {
      this.sv -= 2.6;
    }
  }

  /* ---------- the renderer: one WebGL canvas, shared by every Edward on the page ---------- */
  const VS = `#version 300 es
in vec2 a;out vec2 v;uniform vec2 EX;void main(){v=(a+1.)*EX-1.;gl_Position=vec4(a,0,1);}`;
  // One source, two passes. The first is an eighth of the size: how far each tile can jump ahead, and which lumps
  // can matter in it. The second draws. Rays are parallel, so a tile is a cylinder and the jump is safe.
  // The thumbed surface follows the idea in Narinthon Yangngam's claymation (MIT): dabs that meet in soft ridges.
  const FS = (pre) => `#version 300 es
precision highp float;precision highp int;in vec2 v;const int M=${MAX};
${pre ? "layout(location=0) out vec4 o;layout(location=1) out vec4 o1;uniform vec4 S2[M];uniform float SR[M];" : "out vec4 o;uniform sampler2D T0,T1;uniform vec4 TS;"}
uniform vec4 A[M],Q[M],B[M],C[M],K[M],F,FQ,E1,E2,E3,X[6],G,PL,W,V,R,FI;uniform vec3 R2;uniform int N,HM;uniform float LOW,BOIL,IN;uniform vec2 BW[M];float gh=0.;int mk=-1;
vec3 rot(vec4 q,vec3 p){vec3 t=2.*cross(q.xyz,p);return p+q.w*t+cross(q.xyz,t);}
float prim(vec3 p,int i){p=rot(Q[i],p-A[i].xyz);vec3 b=B[i].xyz;float r=B[i].w,wb=C[i].y,wr=C[i].z,we=1.-wb-wr,d=0.;
 if(we>.002){vec3 e=b+r;float k0=length(p/e),k1=length(p/(e*e));d+=we*(k1<1e-4?-r:k0*(k0-1.)/k1);}
 if(wb>.002){float bw=BW[i].x;float h=gh=smoothstep(0.,1.,p.y/(2.*b.y+r+1e-4)+.5);if(abs(bw)>.002&&abs(bw)<b.y){float x=bw>0.?p.x:-p.x,a=abs(bw),R=(b.y*b.y+a*a)/(2.*a),cx=x+R-a,ay=abs(p.y);p=vec3((R-a)*ay>b.y*cx?length(vec2(x,ay-b.y)):abs(length(vec2(cx,p.y))-R),0.,p.z);}vec3 q=abs(p)-b;d+=wb*(length(max(q,0.))+min(max(q.x,max(q.y,q.z)),0.)-mix(r,C[i].x,h));}
 if(wr>.002){float an=C[i].w;vec2 s=vec2(sin(an),cos(an));vec3 q=vec3(abs(p.x),p.yz);float k=s.y*q.x>s.x*q.y?dot(q.xy,s):length(q.xy);d+=wr*(sqrt(max(0.,dot(q,q)+b.x*b.x-2.*b.x*k))-r);}
 return d;}
vec3 bend(vec3 p){p.xy-=W.xy;float c=cos(W.z),s=sin(W.z);p.xy=vec2(0,.95)+mat2(c,-s,s,c)*(p.xy-vec2(0,.95));p.y/=W.w;p.xz*=sqrt(W.w);vec3 d=p-G.xyz;p-=PL.xyz*exp(-dot(d,d)/(G.w*G.w));
 return p+R.y*.03*sin(p.yzx*6.+R.x*7.)+FI.x*.0075*sin(p.yzx*9.+vec3(1.,4.,2.)+BOIL);}
float body(vec3 p){float d=9.;for(int i=0;i<N;i++){if((mk>>i&1)==0)continue;float e=prim(p,i);if(K[i].w<-.5){float k=A[i].w*.5+.01,h=max(k-abs(d+e),0.)/k;d=max(d,-e)+h*h*k*.25;}else{float k=A[i].w*(1.-BW[i].y*gh)+R.y*.24,h=max(k-abs(d-e),0.)/k;d=min(d,e)-h*h*k*.25;}}return d;}
float glass(vec3 p){if(E2.w<.02||F.w<.02)return 9.;p=rot(FQ,p-F.xyz);float s=F.w*E2.w;p.z+=s*.1;vec3 e=vec3(.545,.37,.2)*s,q=abs(p)/e;vec2 h=q.xy*q.xy;h*=h;float m=sqrt(sqrt(h.x+h.y)),k=length(vec2(m,q.z));return (k-1.)*.2*s*(.55+.45*min(k,2.));}
float map(vec3 p){p=bend(p);return min(body(p),glass(p));}
void cam(out vec3 rt,out vec3 up,out vec3 fw,out vec3 ro){vec2 u=v*V.z;u.y+=V.w;float cy=cos(V.x),sy=sin(V.x),cx=cos(V.y),sx=sin(V.y);rt=vec3(cy,0,sy);fw=-vec3(-sy*cx,sx,cy*cx);up=normalize(cross(-fw,rt));ro=vec3(0,1,0)+rt*u.x+up*(u.y-1.)-fw*4.;}
${
  pre
    ? `void main(){vec3 rt,up,fw,ro;cam(rt,up,fw,ro);float rc=1.45*V.z/R.z+.012,t=1.6,d=9.;bool hit=false;
 for(int i=0;i<40;i++){d=map(ro+fw*t)-rc;if(d<.012){hit=true;break;}t+=d*.82;if(t>6.4)break;}
 float z=hit?clamp((t-1.6)/5.,0.,.999):1.;o=vec4(floor(z*255.)/255.,fract(z*255.),hit?1.:0.,1.);
 vec2 u=v*V.z;u.y+=V.w;ivec4 m=ivec4(0);for(int i=0;i<N;i++){vec2 a=S2[i].xy,b=S2[i].zw-a,q=u-a;float h=clamp(dot(q,b)/max(dot(b,b),1e-6),0.,1.);if(length(q-b*h)<SR[i]+rc)m[i/8]|=1<<(i%8);}o1=vec4(m)/255.;}`
    : `float hash(vec3 p){p=fract(p*.3183+vec3(.71,.113,.419));p*=17.;return fract(p.x*p.y*p.z*(p.x+p.y+p.z));}
float noise(vec3 x){vec3 i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(mix(mix(hash(i),hash(i+vec3(1,0,0)),f.x),mix(hash(i+vec3(0,1,0)),hash(i+vec3(1,1,0)),f.x),f.y),mix(mix(hash(i+vec3(0,0,1)),hash(i+vec3(1,0,1)),f.x),mix(hash(i+vec3(0,1,1)),hash(i+vec3(1,1,1)),f.x),f.y),f.z);}
// a thumb's press is a shallow cup; cups meet in ridges; a few still carry the print
vec3 dabs(vec3 p,float px){vec3 c=floor(p-.5),s=vec3(0),id=vec3(0),q=vec3(0);float sum=.2,best=9.;for(int n=0;n<8;n++){vec3 g=c+vec3(n&1,n>>1&1,n>>2&1),d=p-g-(vec3(hash(g+3.1),hash(g+31.7),hash(g+57.3))*.6+.2);float l=dot(d,d),w=max(0.,1.-l/.49),k=w*w*(.25+1.5*hash(g+77.1));sum+=w*k;s-=d*k;if(l<best){best=l;id=g;q=d;}}
 s*=-2.6/sum;float fine=smoothstep(.45,.15,px*15.);if(fine>0.&&hash(id+11.3)>.72){float a=hash(id+5.1)*6.28;vec3 al=normalize(vec3(cos(a),.4,sin(a))),ov=normalize(cross(al,vec3(.31,.9,.17)));vec2 w=vec2(dot(q,ov),dot(q,al)*.55+.3);float l=length(w);s+=(ov*w.x+al*w.y*.55)/l*cos(l*92.+noise(p*4.)*2.)*1.1*fine*smoothstep(.2,.06,best);}return s;}
float blob(vec2 p,vec2 s,float bd){p.y-=bd*(s.x*.5-p.x*p.x/s.x);float k0=length(p/s),k1=length(p/(s*s));return max(k0*(k0-1.)/max(k1,1e-3),abs(p.x)-s.x);}
float cut(float a,float b){float h=max(.014-abs(a-b),0.)/.014;return max(a,b)+h*h*.0035;}
float heart(vec2 p){p.x=abs(p.x);p.y+=.5;return p.y+p.x>1.?length(p-vec2(.25,.75))-.35355:sqrt(min(dot(p-vec2(0,1),p-vec2(0,1)),dot(p-.5*max(p.x+p.y,0.),p-.5*max(p.x+p.y,0.))))*sign(p.x-p.y);}
float star(vec2 p){float a=atan(p.x,p.y),k=mod(a+.6283,1.2566)-.6283;p=length(p)*vec2(cos(k),abs(sin(k)));vec2 a0=vec2(.98,0),b=vec2(.41,.3)-a0,q=p-a0;return (q.x*b.y-q.y*b.x>0.?1.:-1.)*length(q-b*clamp(dot(q,b)/dot(b,b),0.,1.))-.07;}
// The eye and brow on this side of his face, and only those: worked out once for a point, since a small machine takes
// half a minute to build the picture's program when the same part is written into it many times. SD is the side (-1 your
// left, 1 your right), EA its lid, slope, cheek and wink, EB its brow's height and tilt and how much bigger it is.
float SD=1.;vec4 EA=vec4(0);vec3 EB=vec3(0);
void side(vec2 u){SD=u.x>0.?1.:-1.;EA=SD>0.?vec4(X[0].xz,X[1].xz):vec4(X[0].yw,X[1].yw);EB=SD>0.?vec3(X[2].xz,X[5].y):vec3(X[2].yw,X[5].z);}
vec2 eyeAt(vec2 u,float g){return u-vec2(g*E1.w*.72,.02);}
float TH=0.; // drawn small, his thin lines are drawn thicker
float eye(vec2 p){vec2 z=E1.xy*vec2(.72,1)*(1.+EB.z);z.y=max(.013+TH,z.y*(1.-.93*EA.w));float d=blob(p,z,mix(E1.z,.95,EA.w));
 float sh=max(X[4].z,X[4].w)*(1.-E2.z);if(sh>.01){float k=.16*(1.+EB.z),e=X[4].z>X[4].w?heart(p/(k*1.75)+vec2(0,.02))*k*1.75:star(p/k)*k;d=mix(d,e,sh);}
 d=cut(d,EA.x>.004||abs(EA.y)>.004?p.y-z.y*(1.06-2.*EA.x)+(p.x*SD+z.x*.25*sign(EA.y))*EA.y*.62:-9.);
 return cut(d,EA.z*(1.-sh)>.004?-z.y*(1.06-2.*EA.z)-p.x*p.x/z.x*.55-p.y:-9.);}
float brows(vec2 p){if(X[3].x<.02)return 9.;float t=-SD*EB.y*.55;p.y-=max(.1,E1.y*(1.-.5*EA.x))+.058+.042*EB.x;p.x-=SD*.008;p=vec2(cos(t)*p.x+sin(t)*p.y,cos(t)*p.y-sin(t)*p.x);return blob(p,vec2(.074*(.55+.45*X[3].x),(.0165+TH)*X[3].x),.32);}
vec2 mouthAt(vec2 u){vec2 p=u-vec2(X[3].y*.055,-.225);float t=X[3].z*.42;return vec2(cos(t)*p.x+sin(t)*p.y,cos(t)*p.y-sin(t)*p.x);}
float mouth(vec2 u){vec2 p=mouthAt(u),z=vec2(E3.x,.016+TH+.07*E3.z);p.y+=.012*E3.z*(1.-X[3].w);float d=blob(p,z,-E3.y),flat_=clamp(E3.y*1.4,0.,1.)*clamp(E3.z*2.,0.,1.)*(1.-X[3].w);return flat_>.01?cut(d,p.y-E3.y*p.x*p.x/z.x*.75+E3.y*z.x*.5-z.y*(1.05-.95*flat_)):d;}
vec2 faceAt(vec2 u){return (u-E2.xy)/E3.w;}
// How much of this point is his light, how much a glint in it, his tongue, and the colour in his cheeks; X1 is how far from the light
float X1=9.;
vec4 faceInk(vec3 q,float px){vec2 u=faceAt(q.xy/F.w);side(u);float aa=px/F.w/E3.w;TH=clamp(aa*.45-.004,0.,.012);vec2 p=eyeAt(u,SD);float m=mouth(u),e=eye(p);X1=min(min(e,m),brows(p));vec4 o=vec4(smoothstep(aa,-aa,X1),0,0,0);
 float k=1.+.45*X[5].w,op=step(.08,E1.y)*(1.-EA.w)*(1.-E2.z);
 o.y=smoothstep(aa,-aa,length((p-vec2(-.028,min(.055,E1.y*.5)))/vec2(.8,1.))-.026*k)*op;if(X[5].w>.02)o.y=max(o.y,smoothstep(aa,-aa,length(p-vec2(.03,-E1.y*.42))-.017*X[5].w)*op*.8);o.y*=step(e,0.);
 if(X[4].y>.01){vec2 t=eyeAt(u,1.)-vec2(E1.x*.5,-E1.y-.035);t.x/=1.-clamp(t.y*7.,-.4,.85);float d=smoothstep(aa,-aa,length(t)-.034*X[4].y);o.y=max(o.y,d*.9);o.x=max(o.x,d);}
 if(X[5].x>.01&&E3.z>.2){vec2 t=mouthAt(u);float d=length((t-vec2(0,-E3.y*E3.x*.45-.062*E3.z))/vec2(1.15,.85))-E3.x*.55*(.4+.6*X[5].x);o.z=smoothstep(aa,-aa,max(d,m+.009))*step(.05,X[5].x);}
 if(X[4].x>.01){vec2 t=vec2(abs(u.x)-E1.w*.72-.135,u.y+.13)/vec2(.085,.05);o.w=X[4].x*exp(-dot(t,t)*1.1)*(1.-o.x);}return o;}
// Which way out of his light it is, from the picture's own neighbours
vec2 inkSlope(vec2 u){vec2 a=dFdx(u),b=dFdy(u),d=vec2(dFdx(X1),dFdy(X1));float k=a.x*b.y-a.y*b.x;return abs(k)<1e-12?vec2(0):clamp(vec2(d.x*b.y-d.y*a.y,d.y*a.x-d.x*b.x)/k,-1.,1.);}
// His light has some depth: fuller at the foot, deeper under the lid, and it glows a little on the glass around it
vec3 lit(vec3 c,vec4 k,vec2 u){u=faceAt(u);float in_=smoothstep(.0,-.05,X1);vec3 e=R2*mix(1.36,1.02,smoothstep(-E1.y,E1.y,u.y-.02))+.05;e=mix(e*1.04,e,in_);float gl=smoothstep(.075,0.,X1);c+=R2*.045*gl*gl*(1.-k.x);c=mix(c,vec3(1.,.30,.33),k.w*.62);c=mix(c,e,k.x);c=mix(c,vec3(1.,.36,.36),k.z*k.x*.9);return mix(c,vec3(1),k.y*k.x*.9);}
// a visor set into his head: a rounded pane, a thin gap round it, clay on the lip. How far from its edge, and which way is out
vec3 pane(vec2 u,float s){vec2 e=vec2(.545,.375)*s,a=u/e,b=a*a*a;float m=max(1e-4,sqrt(sqrt(dot(a*a,a*a)))),l=m*m*m;vec2 g=b/e/l;float k=max(1e-3,length(g));return vec3((m-1.)/k,g/k);}
vec3 lip(vec3 n,vec3 out_,float d,float w){return normalize(n+w*out_*(d<0.?.95*smoothstep(-.045,0.,d):-.6*smoothstep(.03,0.,d)));}
vec3 sky(vec3 r,vec3 L){float y=r.y*.5+.5;return mix(vec3(.20,.17,.15),vec3(.75,.86,.98),smoothstep(.35,.7,y))+vec3(1.2,1.1,.95)*smoothstep(.72,.9,dot(r,L));}
void main(){vec3 rt,up,fw,ro;cam(rt,up,fw,ro);float px=2.*V.z/R.z;vec4 a0=texelFetch(T0,ivec2(min(gl_FragCoord.xy-TS.xy,TS.w-1.)/TS.z),0),a1=texelFetch(T1,ivec2(min(gl_FragCoord.xy-TS.xy,TS.w-1.)/TS.z),0);
 vec4 ground=vec4(0);if(R.w>0.&&fw.y<-.01){float g=-ro.y/fw.y;vec3 gp=ro+fw*g;if(abs(gp.x)<1.7&&g>0.&&abs(gp.z)<1.7){float e=map(gp+vec3(0,.05,0)),f=map(gp+vec3(.02,.3,.05));float s=.34*exp(-max(e,0.)*13.)+.2*exp(-max(f,0.)*5.);s*=smoothstep(1.38,.95,abs(dot(gp,rt)));ground=vec4(.05,.08,.1,1.)*clamp(s,0.,.5)*R.w;}}
 if(a0.b<.5){o=ground;return;}
 ivec4 mb=ivec4(a1*255.+.5);int near=mb.x|mb.y<<8|mb.z<<16|mb.w<<24;if(dot(PL.xyz,PL.xyz)<1e-5&&R.y<.01)mk=near;
 float t=1.6+5.*(a0.r+a0.g/255.)-.004,d=1.,mn=9.,tb=t;bool hit=false;
 for(int i=0;i<56;i++){d=map(ro+fw*t);if(d<mn){mn=d;tb=t;}if(d<.002){hit=true;break;}t+=d*.84;if(t>6.4)break;}
 float cov=hit?1.:smoothstep(px*1.2,0.,mn);if(cov<.01){o=ground;return;}if(!hit)t=tb;
 vec3 p=ro+fw*t;vec2 e=vec2(1,-1)*max(.0035,px*.35);vec3 n=normalize(e.xyy*map(p+e.xyy)+e.yyx*map(p+e.yyx)+e.yxy*map(p+e.yxy)+e.xxx*map(p+e.xxx));if(dot(n,fw)>-.02)n=normalize(n-fw*(dot(n,fw)+.02));
 vec3 q=bend(p);float db=body(q),dg=glass(q);float gv=smoothstep(-px*.6,px*.6,db-dg);bool gl=gv>.5;vec3 c=vec3(0);float w=0.,gw=0.,hw=0.,sh=.014+R.y*.12,best=9.,next=9.;int bi=0;
 for(int i=0;i<N;i++)if((mk>>i&1)==1&&K[i].w>-.5){float x=prim(q,i);if(x<best){next=best;best=x;bi=i;}else next=min(next,x);}
 for(int i=0;i<N;i++)if((mk>>i&1)==1&&K[i].w>-.5){float k=exp(-(prim(q,i)-best)/sh);c+=K[i].rgb*k;gw+=K[i].w*k;w+=k;if((HM>>i&1)==1)hw+=k;}c/=w;gw/=w;hw/=w;
 vec3 L=normalize(rt*-.55+up*.75-fw*.6),L2=normalize(rt*.8+up*.1-fw*.25);float th=FI.x,gs=FI.y,je=FI.z,me=FI.w,worn=0.;vec3 n0=n;
 if(gv<1.&&th>.01){vec3 lp=rot(Q[bi],q-A[bi].xyz)+float(bi)*3.7+BOIL*.03;float am=th*mix(.5,1.,smoothstep(0.,.05,next-best));vec3 s=dabs(lp*3.3*vec3(1.2,.85,1.1),px*3.3);if(LOW<.5)s=s+.55*dabs(lp*8.+5.,px*8.);vec4 iq=vec4(-Q[bi].xyz,Q[bi].w);s=rot(iq,s);n=normalize(n-(s-n*dot(s,n))*.27*am);worn=(noise(lp*2.6)+.5*noise(lp*9.)-.75)*th;}
 vec3 fq=rot(FQ,q-F.xyz);float gap=0.;if(IN>.02&&F.w>.03&&fq.z>-.6*F.w){vec3 e=pane(fq.xy,F.w*IN);vec3 fn=rot(FQ,n);if(fn.z>-.1){e.x/=clamp(fn.z,.22,1.);}else e.x=1.;float on=smoothstep(.35,.65,hw);n=lip(n,rot(vec4(-FQ.xyz,FQ.w),vec3(e.yz,0.)),e.x,on);gv=max(gv,on*smoothstep(px*.7,-px*.7,e.x));gap=on*smoothstep(.007+px,.002,abs(e.x-.002));}
 mk=-1;float ao=clamp(.35+.65*(map(p+n0*.12)/.12*.6+map(p+n0*.3)/.3*.4),0.,1.),s=1.,tt=.06;for(int i=0;i<(LOW>.5?4:9);i++){float x=map(p+n0*.02+L*tt);s=min(s,.5+.5*x/(.16*tt));if(s<0.)break;tt+=clamp(x,.05,LOW>.5?.4:.22);}s=smoothstep(0.,1.,clamp(s,0.,1.));
 float nl=dot(n,L),df=clamp(nl*.74+.26,0.,1.)*mix(.42,1.,s),fr=pow(1.-clamp(dot(n,-fw),0.,1.),3.);vec3 hv=normalize(L-fw);float nh=max(dot(n,hv),0.),sp=(pow(nh,mix(18.,90.,gs))*mix(.10,.75,gs))*s;c*=1.+worn*.22;
 vec3 col=c*(vec3(1.02,.94,.83)*df+vec3(.22,.27,.33)*(.5+.5*dot(n,up))*ao+c*vec3(.22,.12,.07)*(1.-df)*ao+vec3(.18,.2,.2)*max(dot(n,L2),0.)*ao)+sp+fr*mix(.05,.3,gs)*ao;
 if(je>.01){float thk=clamp(-body(bend(p+fw*.35))*2.6,0.,1.);vec3 dc=c*c*vec3(1.,.82,.6);vec3 jc=dc*mix(1.05,.42,thk)*(.55+.45*s)+dc*pow(clamp(dot(-L,n)*.5+.5,0.,1.),2.)*.9+sp*1.5+fr*.22;col=mix(col,jc,je);}
 if(me>.01){vec3 mc=mix(c,vec3(.8),.25)*sky(reflect(fw,n),L)*mix(.45,1.,ao)*mix(.6,1.,s)+sp;col=mix(col,mc,me);}
 col=mix(col,c*(1.05+.55*max(dot(n,-fw),0.))+vec3(.25)*pow(nh,40.),gw);
 vec4 ink=F.w>.03&&fq.z>-.3*F.w?faceInk(fq,px):vec4(0);vec2 eg=inkSlope(fq.xy/F.w);
 if(gv>0.){vec3 rf=reflect(fw,n);float win=smoothstep(.55,.75,dot(rf,L))*.05+pow(max(dot(rf,L),0.),60.)*.8;vec2 uu=fq.xy/F.w;vec3 gc=vec3(.004,.009,.009)+vec3(.008,.035,.028)*smoothstep(.2,-.5,uu.y)+win*vec3(.8,.95,1.)+fr*vec3(.10,.15,.15);
  float halo=exp(-dot(uu*vec2(1.5,2.4),uu*vec2(1.5,2.4))*2.2);gc+=R2*halo*.05;gc=lit(gc,ink,uu);
  // in clay the visor is a slab of dark clay, and his eyes are two pressed-on pieces of green
  float ck=th*(1.-me)*step(.5,th);if(ck>.01){vec4 iq=vec4(-FQ.xyz,FQ.w);float ed=X1;vec3 m=dabs(fq*4.+9.,px*4.)*.2*(1.-ink.x*.6);vec3 bn=normalize(n-rot(iq,m)+rot(iq,vec3(eg,0.))*(smoothstep(-.035,.0,ed)*.75*ink.x-smoothstep(.022,.0,ed)*.35*(1.-ink.x)));
   float bl=clamp(dot(bn,L)*.8+.2,0.,1.)*mix(.5,1.,s);vec3 bc=mix(vec3(.022,.034,.036),R2*.95,ink.x);bc=bc*(vec3(1.25,1.18,1.05)*bl+vec3(.3,.36,.42)*ao)+R2*ink.x*.16+pow(max(dot(bn,hv),0.),22.)*.07*s+fr*.02;gc=mix(gc,bc,ck);}col=mix(col,gc,gv);}
 if(IN>.02)col*=1.-.75*gap;
 else if(E2.w<.5&&gv<=0.){col=mix(col,vec3(.012,.02,.022)+pow(nh,40.)*.25,ink.x*(1.-E2.w));col=mix(col,vec3(1),ink.y*ink.x*.9);}
 col=max(mix(vec3(dot(col,vec3(.3,.59,.11))),col,1.18),0.);col=1.-exp(-col*1.6);col=pow(clamp(col,0.,1.),vec3(1./2.2));col=mix(col,col*col*(3.-2.*col),.45);o=vec4(col*cov,cov)+ground*(1.-cov);}`
}`;
  let gl, progs, cv, tile;
  const TILE = 8;
  function build(pre) {
    const prog = gl.createProgram();
    for (const [t, s] of [
      [gl.VERTEX_SHADER, VS],
      [gl.FRAGMENT_SHADER, FS(pre)],
    ]) {
      const x = gl.createShader(t);
      gl.shaderSource(x, s);
      gl.compileShader(x);
      if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(x));
      gl.attachShader(prog, x);
    }
    gl.bindAttribLocation(prog, 0, "a");
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(prog) || "link");
    return { prog, U: new Proxy({}, { get: (o, k) => (k in o ? o[k] : (o[k] = gl.getUniformLocation(prog, k))) }) };
  }
  function boot() {
    cv = document.createElement("canvas");
    gl = cv.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: false, preserveDrawingBuffer: true });
    if (!gl) throw Error("This browser has no WebGL 2.");
    cv.addEventListener("webglcontextlost", (e) => {
      e.preventDefault();
      gl = null;
    });
    progs = [build(true), build(false)];
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    tile = {
      fb: gl.createFramebuffer(),
      tx: [0, 1].map((i) => {
        const t = gl.createTexture();
        gl.activeTexture(gl.TEXTURE0 + i);
        gl.bindTexture(gl.TEXTURE_2D, t);
        gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, 256, 256);
        for (const p of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, p, gl.NEAREST);
        return t;
      }),
    };
    gl.bindFramebuffer(gl.FRAMEBUFFER, tile.fb);
    tile.tx.forEach((t, i) => gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0 + i, gl.TEXTURE_2D, t, 0));
    gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1]);
  }
  const buf = [0, 1, 2, 3, 4, 5].map(() => new Float32Array(MAX * 4)),
    rad = new Float32Array(MAX),
    bows = new Float32Array(MAX * 2);
  function draw(l, canvas, o = {}) {
    if (!gl || gl.isContextLost()) boot();
    const d = o.scale || Math.min(2, devicePixelRatio || 1),
      W = canvas.clientWidth || canvas.width,
      H = canvas.clientHeight || canvas.height;
    if (!W || !H) return;
    const k = Math.min(1, (o.max || 720) / (Math.max(W, H) * d)),
      w = Math.round(W * d * k),
      h = Math.round(H * d * k),
      s = Math.min(w, h),
      x0 = (w - s) >> 1,
      y0 = (h - s) >> 1;
    if (cv.width < w || cv.height < h) {
      cv.width = Math.max(cv.width, w);
      cv.height = Math.max(cv.height, h);
    }
    const breath = Math.sin((l.t * TAU) / 4.6),
      n = l.s.length,
      span = o.span || 1.42,
      mid = o.mid ?? 1.1,
      sq = clamp(l.sq * (1 + breath * 0.012), 0.6, 1.5),
      vq = qm(qa(X, l.view[1]), qa(Y, l.view[0])),
      whole = qa(Z, l.whole[2]);
    const flat2 = (p) => {
      p = [p[0] / Math.sqrt(sq), p[1] * sq - 0.95, p[2] / Math.sqrt(sq)];
      p = add(qr(whole, p), [l.whole[0], 0.95 + l.whole[1] - 1, 0]);
      const c = qr(vq, p);
      return [c[0], c[1] + 1];
    };
    const reach = [];
    for (let i = n - 1, m = 0; i >= 0; i--) reach[i] = m = Math.max(m, l.s[i].v[19]);
    l.s.forEach((s, i) => {
      const v = s.v,
        P = l.posed(s),
        q = P.slice(3),
        pul = s.p.move.find((m) => m.do === "pulse"),
        z = 1 + (pul ? Math.sin(TAU * (l.t / pul.every + pul.late)) * pul.by * s.on : 0),
        b = [7, 8, 9].map((j) => Math.max(0, v[j]) * z),
        r = Math.max(0.001, v[13]) * z,
        r2 = Math.max(0.001, v[14]) * z,
        soft = Math.max(0.006, v[19]);
      buf[0].set([P[0], P[1], P[2], soft], i * 4);
      buf[1].set(qi(q), i * 4);
      buf[2].set([...b, r], i * 4);
      buf[3].set([r2, clamp(v[15], 0, 1), clamp(v[16], 0, 1), clamp(v[17], 0.05, 180) * D], i * 4);
      buf[4].set([Math.max(0, v[10]), Math.max(0, v[11]), Math.max(0, v[12]), s.p.cut ? -1 : clamp(v[18], 0, 1)], i * 4);
      const ring = v[16] > 0.01,
        ax = ring ? -1 : b.indexOf(Math.max(...b)),
        arm = ring ? [0, 0, 0] : mul(qr(q, [X, Y, Z][ax]), b[ax]),
        pp = P.slice(0, 3),
        e0 = flat2(sub(pp, arm)),
        e1 = flat2(add(pp, arm));
      buf[5].set([...e0, ...e1], i * 4);
      rad[i] =
        ((ring ? Math.max(b[0], b[1], b[2]) : Math.hypot(...b.map((n, j) => (j === ax ? 0 : n)))) + Math.max(r, r2)) * 1.12 +
        reach[i] +
        0.03 +
        Math.abs(v[20]);
      bows[i * 2] = v[20] * clamp(v[15], 0, 1);
      bows[i * 2 + 1] = s.p.taper || 0;
    });
    const f = l.face,
      bk =
        l.mood === "sleep" || l.mood === "happy"
          ? 0
          : l.bl < 0.12
            ? ease(l.bl / 0.12)
            : l.bl < 0.3
              ? 1 - ease((l.bl - 0.12) / 0.18)
              : 0,
      li = rgb(l.ink || (l.mood === "want" ? "amber" : "light")),
      S = Math.ceil(s / TILE);
    gl.disable(gl.BLEND);
    gl.enable(gl.SCISSOR_TEST);
    [
      [progs[0], S],
      [progs[1], s],
    ].forEach(([{ prog, U }, size], pass) => {
      gl.useProgram(prog);
      "AQBCK".split("").forEach((u, i) => gl.uniform4fv(U[u + "[0]"], buf[i]));
      gl.uniform1i(U.N, n);
      gl.uniform1f(U.IN, l.inset);
      gl.uniform1i(U.HM, l.on ? l.s.reduce((m, s, i) => (l.on.includes(s.p.id) ? m | (1 << i) : m), 0) : 0);
      gl.uniform2fv(U["BW[0]"], bows);
      gl.uniform4f(U.F, f[0], f[1], f[2], Math.max(0, f[7]) * (1 - l.melt * (l.swap ? 0.97 : 0.25)));
      gl.uniform4f(U.FQ, ...qi(f.slice(3, 7)));
      showFace(gl, U, f, l.look, clamp(f[8], 0, 1), bk, l.view);
      gl.uniform3f(U.R2, ...li);
      gl.uniform4f(U.G, ...l.grab, 0.55);
      gl.uniform4f(U.PL, ...l.pull, 0);
      gl.uniform4f(U.W, l.whole[0], l.whole[1], l.whole[2] * D, sq);
      gl.uniform4f(U.V, l.view[0] * D, l.view[1] * D, span, mid);
      gl.uniform4f(U.R, l.t, l.melt, pass ? s : s / TILE, o.shadow ?? 1);
      gl.uniform4f(U.FI, ...l.fin.map((v) => clamp(v, 0, 1)));
      gl.uniform1f(U.BOIL, l.boil);
      gl.uniform1f(U.LOW, o.low ? 1 : 0);
      // the tiles cover whole blocks of eight pixels, so their clip space is a little wider than the picture's
      if (!pass) {
        gl.uniform4fv(U["S2[0]"], buf[5]);
        gl.uniform1fv(U["SR[0]"], rad);
        gl.bindFramebuffer(gl.FRAMEBUFFER, tile.fb);
        gl.uniform2f(U.EX, (S * TILE) / s, (S * TILE) / s);
        gl.viewport(0, 0, S, S);
        gl.scissor(0, 0, S, S);
      } else {
        gl.uniform1i(U.T0, 0);
        gl.uniform1i(U.T1, 1);
        gl.uniform4f(U.TS, x0, y0, TILE, s);
        gl.uniform2f(U.EX, 1, 1);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.viewport(0, 0, w, h);
        gl.scissor(0, 0, w, h);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.viewport(x0, y0, s, s);
        gl.scissor(x0, y0, s, s);
      }
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    });
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const c = canvas.getContext("2d");
    c.clearRect(0, 0, w, h);
    c.drawImage(cv, 0, cv.height - h, w, h, 0, 0, w, h);
  }

  /* ---------- the same clay for a weak screen: a mesh pressed out on the CPU, a few poses a second ---------- */
  // Raymarching asks more of a Raspberry Pi than it has. A mesh costs a few milliseconds a pose and nothing to redraw,
  // and claymation holds each pose anyway.
  const MV = `#version 300 es
precision highp float;in vec3 p,n;in vec4 c,l;in vec3 e;uniform vec4 W,V,G,PL;uniform float Z;out vec3 vn,q;out vec4 vc,vl;out vec3 ve;
void main(){q=p;vec3 a=p;vec3 d=a-G.xyz;a+=PL.xyz*exp(-dot(d,d)/(G.w*G.w));a.xz/=sqrt(W.w);a.y*=W.w;float s=sin(W.z),k=cos(W.z);mat2 r=mat2(k,s,-s,k);a.xy=r*(a.xy-vec2(0,.95))+vec2(0,.95)+W.xy;vec3 m=n;m.xy=r*m.xy;
 float cy=cos(V.x),sy=sin(V.x),cx=cos(V.y),sx=sin(V.y);vec3 rt=vec3(cy,0,sy),fw=-vec3(-sy*cx,sx,cy*cx),up=normalize(cross(-fw,rt));a.y-=1.;gl_Position=vec4(dot(a,rt)/V.z,(dot(a,up)+1.-V.w)/V.z,dot(a,fw)/4.+Z,1);vn=m;vc=c;vl=l;ve=e;}`;
  const MF = () => {
    const src = FS(false),
      cut = (a, b) => src.slice(src.indexOf(a), src.indexOf(b));
    return `#version 300 es
precision highp float;in vec3 vn,q;in vec4 vc,vl;in vec3 ve;out vec4 o;uniform vec4 V,F,FQ,E1,E2,E3,X[6],FI;uniform vec3 R2;uniform float PX,LOW,BOIL,IN;uniform int VIS;
${cut("vec3 rot(", "float prim(")}${cut("float hash(", "void main(")}
void main(){float cy=cos(V.x),sy=sin(V.x),cx=cos(V.y),sx=sin(V.y);vec3 rt=vec3(cy,0,sy),fw=-vec3(-sy*cx,sx,cy*cx),up=normalize(cross(-fw,rt));vec3 n=normalize(vn),c=vc.rgb,L=normalize(rt*-.55+up*.75-fw*.6),L2=normalize(rt*.8+up*.1-fw*.25),hv=normalize(L-fw);
 float th=FI.x,gs=FI.y,ao=ve.x,s=ve.y;vec3 fq=rot(FQ,q-F.xyz);vec4 ink=F.w>.03&&fq.z>-.3*F.w?faceInk(fq,PX):vec4(0);vec2 eg=inkSlope(fq.xy/F.w);vec3 col=vec3(0);float iv=0.,gap=0.;if(VIS==0&&IN>.02&&F.w>.03&&fq.z>-.6*F.w){vec3 e=pane(fq.xy,F.w*IN);vec3 fn=rot(FQ,n);if(fn.z>-.1){e.x/=clamp(fn.z,.22,1.);}else e.x=1.;float on=smoothstep(.35,.65,ve.z);n=lip(n,rot(vec4(-FQ.xyz,FQ.w),vec3(e.yz,0.)),e.x,on);iv=on*smoothstep(PX*.7,-PX*.7,e.x);gap=on*smoothstep(.007+PX,.002,abs(e.x-.002));}
 if(VIS==0){if(th>.01){vec3 g=dabs(vl.xyz*3.3*vec3(1.2,.85,1.1),PX*3.3);if(LOW<.5)g+=.55*dabs(vl.xyz*8.+5.,PX*8.);n=normalize(n-(g-n*dot(g,n))*.27*th*vl.w);c*=1.+.22*th*(noise(vl.xyz*2.6)*1.4-.7);}
  float df=clamp(dot(n,L)*.74+.26,0.,1.)*mix(.42,1.,s),fr=pow(1.-clamp(dot(n,-fw),0.,1.),3.),nh=max(dot(n,hv),0.),sp=pow(nh,mix(18.,90.,gs))*mix(.10,.75,gs)*s;
  col=c*(vec3(1.02,.94,.83)*df+vec3(.22,.27,.33)*(.5+.5*dot(n,up))*ao+c*vec3(.22,.12,.07)*(1.-df)*ao+vec3(.18,.2,.2)*max(dot(n,L2),0.)*ao)+sp+fr*mix(.05,.3,gs)*ao;
  if(FI.w>.01)col=mix(col,mix(c,vec3(.8),.25)*sky(reflect(fw,n),L)*mix(.45,1.,ao)+sp,FI.w);
  if(FI.z>.01){vec3 dc=c*c*vec3(1.,.82,.6);col=mix(col,dc*mix(1.05,.5,max(dot(n,-fw),0.))+dc*pow(clamp(dot(-L,n)*.5+.5,0.,1.),2.)*.9+sp*1.5+fr*.22,FI.z);}
  col=mix(col,c*(1.05+.55*max(dot(n,-fw),0.))+vec3(.25)*pow(nh,40.),vc.a);if(E2.w<.5&&IN<.02){col=mix(col,vec3(.012,.02,.022)+pow(nh,40.)*.25,ink.x*(1.-E2.w));col=mix(col,vec3(1),ink.y*ink.x*.9);}}
 if(VIS==1||iv>0.){vec3 was=col;vec2 uu=fq.xy/F.w;vec3 rf=reflect(fw,n);float fr=pow(1.-clamp(dot(n,-fw),0.,1.),3.),win=smoothstep(.55,.75,dot(rf,L))*.05+pow(max(dot(rf,L),0.),60.)*.8;col=vec3(.004,.009,.009)+vec3(.008,.035,.028)*smoothstep(.2,-.5,uu.y)+win*vec3(.8,.95,1.)+fr*vec3(.10,.15,.15)+R2*.03;col=lit(col,ink,uu);
  float ck=th*(1.-FI.w)*step(.5,th);if(ck>.01){vec4 iq=vec4(-FQ.xyz,FQ.w);float ed=X1;vec3 m=dabs(fq*4.+9.,PX*4.)*.2*(1.-ink.x*.6);vec3 bn=normalize(n-rot(iq,m)+rot(iq,vec3(eg,0.))*(smoothstep(-.035,.0,ed)*.75*ink.x-smoothstep(.022,.0,ed)*.35*(1.-ink.x)));float bl=clamp(dot(bn,L)*.8+.2,0.,1.);vec3 bc=mix(vec3(.022,.034,.036),R2*.95,ink.x);col=mix(col,bc*(vec3(1.25,1.18,1.05)*bl+vec3(.3,.36,.42))+R2*ink.x*.16+pow(max(dot(bn,hv),0.),22.)*.07,ck);}if(VIS==0)col=mix(was,col,iv);}
 col*=1.-.75*gap;col=max(mix(vec3(dot(col,vec3(.3,.59,.11))),col,1.18),0.);col=1.-exp(-col*1.6);col=pow(clamp(col,0.,1.),vec3(1./2.2));col=mix(col,col*col*(3.-2.*col),.45);o=vec4(col,1);}`;
  };
  // press a mesh out of the lumps, in his own space: the whole-body moves are left to the vertex shader
  let FD = new Float32Array(0),
    VI = new Int32Array(0);
  let CAP, OUT;
  /** Room for this many points. A live Edward needs little; a still that is drawn once can be much finer. */
  function roomFor(points) {
    CAP = points;
    OUT = { v: new Float32Array(17 * CAP), ix: new Uint32Array(CAP * 6), nv: 0, ni: 0 };
  }
  roomFor(24000);
  // A bulky shape can need more points than there is room for, and would lose its front: press it a little coarser.
  function press(l, G) {
    for (;;) {
      const m = pressAt(l, G);
      if (!m || m.nv < CAP || G < 24) return m;
      G = Math.floor(G * 0.85);
    }
  }
  function pressAt(l, G) {
    const P = l.s.map((o) => {
      const v = o.v,
        p = l.posed(o),
        pul = o.p.move.find((m) => m.do === "pulse"),
        z = 1 + (pul ? Math.sin(TAU * (l.t / pul.every + pul.late)) * pul.by * o.on : 0),
        q = p.slice(3),
        b = [7, 8, 9].map((j) => Math.max(0, v[j]) * z),
        r = Math.max(0.001, v[13]) * z,
        r2 = Math.max(0.001, v[14]) * z,
        wb = clamp(v[15], 0, 1),
        wr = clamp(v[16], 0, 1),
        [x, y, zz, w] = qi(q);
      return {
        p,
        b,
        r,
        r2,
        wb,
        wr,
        we: 1 - wb - wr,
        sn: Math.sin(clamp(v[17], 0.05, 180) * D),
        cs: Math.cos(clamp(v[17], 0.05, 180) * D),
        k: Math.max(0.006, v[19]) + l.melt * 0.24,
        bow: v[20] * wb * z,
        cut: o.p.cut,
        tp: o.p.taper || 0,
        hd: l.on && l.on.includes(o.p.id),
        c: [Math.max(0, v[10]), Math.max(0, v[11]), Math.max(0, v[12]), clamp(v[18], 0, 1)],
        m: [
          1 - 2 * (y * y + zz * zz),
          2 * (x * y - zz * w),
          2 * (x * zz + y * w),
          2 * (x * y + zz * w),
          1 - 2 * (x * x + zz * zz),
          2 * (y * zz - x * w),
          2 * (x * zz - y * w),
          2 * (y * zz + x * w),
          1 - 2 * (x * x + y * y),
        ],
        R: Math.hypot(...b) * (wr > 0.5 ? 1 : 1) + Math.max(r, r2) + Math.abs(v[20]),
        d: 0,
      };
    });
    for (let i = P.length - 1, m = 0; i >= 0; i--) P[i].far = m = Math.max(m, P[i].k);
    let lx = 0,
      ly = 0,
      lz = 0,
      lh = 0;
    const prim = (o, X, Y, Z) => {
      const m = o.m,
        a = X - o.p[0],
        b = Y - o.p[1],
        c = Z - o.p[2],
        x = (lx = m[0] * a + m[1] * b + m[2] * c),
        y = (ly = m[3] * a + m[4] * b + m[5] * c),
        z = (lz = m[6] * a + m[7] * b + m[8] * c),
        B = o.b,
        r = o.r;
      let d = 0;
      if (o.we > 0.002) {
        const ex = B[0] + r,
          ey = B[1] + r,
          ez = B[2] + r,
          ux = x / ex,
          uy = y / ey,
          uz = z / ez,
          k0 = Math.sqrt(ux * ux + uy * uy + uz * uz),
          vx = ux / ex,
          vy = uy / ey,
          vz = uz / ez,
          k1 = Math.sqrt(vx * vx + vy * vy + vz * vz);
        d += o.we * (k1 < 1e-4 ? -r : (k0 * (k0 - 1)) / k1);
      }
      if (o.wb > 0.002) {
        let x = lx,
          yy = y;
        let h = y / (2 * B[1] + r + 1e-4) + 0.5;
        h = lh = h < 0 ? 0 : h > 1 ? 1 : h * h * (3 - 2 * h);
        const a = o.bow < 0 ? -o.bow : o.bow;
        if (a > 0.002 && a < B[1]) {
          x = o.bow > 0 ? x : -x;
          const R = (B[1] * B[1] + a * a) / (2 * a),
            c = x + R - a,
            ay = y < 0 ? -y : y;
          x = (R - a) * ay > B[1] * c ? Math.sqrt(x * x + (ay - B[1]) * (ay - B[1])) : Math.abs(Math.sqrt(c * c + y * y) - R);
          yy = 0;
        }
        const qx = Math.abs(x) - B[0],
          qy = Math.abs(yy) - B[1],
          qz = Math.abs(z) - B[2],
          mx = qx > 0 ? qx : 0,
          my = qy > 0 ? qy : 0,
          mz = qz > 0 ? qz : 0;
        d += o.wb * (Math.sqrt(mx * mx + my * my + mz * mz) + Math.min(Math.max(qx, qy, qz), 0) - (r + (o.r2 - r) * h));
      }
      if (o.wr > 0.002) {
        const ax = Math.abs(x),
          k = o.cs * ax > o.sn * y ? ax * o.sn + y * o.cs : Math.sqrt(ax * ax + y * y);
        d += o.wr * (Math.sqrt(Math.max(0, x * x + y * y + z * z + B[0] * B[0] - 2 * B[0] * k)) - r);
      }
      return d;
    };
    const th = l.fin[0] * 0.0075,
      bo = l.boil,
      field = (S, X, Y, Z) => {
        if (th) {
          const a = X,
            b = Y,
            c = Z;
          X += th * Math.sin(b * 9 + 1 + bo);
          Y += th * Math.sin(c * 9 + 4 + bo);
          Z += th * Math.sin(a * 9 + 2 + bo);
        }
        let d = 9;
        for (let i = 0; i < S.length; i++) {
          const o = S[i];
          let e = prim(o, X, Y, Z);
          if (o.cut) {
            e = -e;
            const k = o.k * 0.5 + 0.01,
              h = Math.max(k - Math.abs(d - e), 0) / k;
            d = Math.max(d, e) + h * h * k * 0.25;
            continue;
          }
          const g = d - e,
            k = o.tp ? o.k * (1 - o.tp * lh) : o.k,
            h = k - (g < 0 ? -g : g);
          d = e < d ? e : d;
          if (h > 0) d -= ((h * h) / k) * 0.25;
        }
        return d;
      };
    // melting lumps swell where they meet, so look further out
    const room = 0.06 + l.melt * 0.4,
      lo = [9, 9, 9],
      hi = [-9, -9, -9];
    for (const o of P)
      if (!o.cut)
        for (let j = 0; j < 3; j++) {
          const e =
            o.wr > 0.5
              ? o.R
              : Math.abs(o.m[j]) * o.b[0] +
                Math.abs(o.m[3 + j]) * o.b[1] +
                Math.abs(o.m[6 + j]) * o.b[2] +
                Math.max(o.r, o.r2) +
                Math.abs(o.bow);
          lo[j] = Math.min(lo[j], o.p[j] - e - room);
          hi[j] = Math.max(hi[j], o.p[j] + e + room);
        }
    const h = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) / G,
      BK = 4,
      n = [0, 1, 2].map((j) => Math.ceil(((hi[j] - lo[j]) / h + 1) / BK) * BK),
      [nx, ny, nz] = n,
      N = nx * ny * nz;
    if (FD.length < N) {
      FD = new Float32Array(N);
      VI = new Int32Array(N);
    }
    const Fd = FD,
      Vi = VI;
    Vi.fill(-1, 0, N);
    const at = (i, j, k) => i + nx * (j + ny * k),
      sx = nx,
      sy = nx * ny,
      act = [],
      rad = h * BK * 0.5 * 1.7321 + h;
    for (let K = 0; K < nz; K += BK)
      for (let J = 0; J < ny; J += BK)
        for (let I = 0; I < nx; I += BK) {
          const X = lo[0] + (I + 1.5) * h,
            Y = lo[1] + (J + 1.5) * h,
            Z = lo[2] + (K + 1.5) * h;
          let mn = 9;
          for (const o of P) {
            o.d = prim(o, X, Y, Z);
            if (!o.cut && o.d < mn) mn = o.d;
          }
          const far = mn - room > rad;
          let S = null;
          if (!far) S = P.filter((o) => (o.cut ? o.d < rad + 0.1 : o.d - o.far < mn + 2 * rad));
          const f = far ? mn : field(S, X, Y, Z),
            skip = far || f < -rad - room - 0.04;
          for (let k = K; k < K + BK; k++)
            for (let j = J; j < J + BK; j++)
              for (let i = I, a = at(I, j, k); i < I + BK; i++, a++)
                Fd[a] = skip ? f : field(S, lo[0] + i * h, lo[1] + j * h, lo[2] + k * h);
          if (!skip) act.push(I, J, K, S);
        }
    // a coarse look back into the same grid gives the shade in the creases and the shadow he throws on himself
    const look = (X, Y, Z) => {
      const i = Math.round((X - lo[0]) / h),
        j = Math.round((Y - lo[1]) / h),
        k = Math.round((Z - lo[2]) / h);
      return i < 0 || j < 0 || k < 0 || i >= nx || j >= ny || k >= nz ? 0.5 : Fd[at(i, j, k)];
    };
    const cy = Math.cos(l.view[0] * D),
      sy2 = Math.sin(l.view[0] * D),
      cx = Math.cos(l.view[1] * D),
      sx2 = Math.sin(l.view[1] * D),
      rt = [cy, 0, sy2],
      fw = [sy2 * cx, -sx2, -cy * cx],
      up = norm(cross(mul(fw, -1), rt)),
      L = norm(add(add(mul(rt, -0.55), mul(up, 0.75)), mul(fw, -0.6)));
    const V = OUT.v,
      IX = OUT.ix;
    let nv = 0,
      ni = 0;
    for (let b = 0; b < act.length; b += 4) {
      const I = act[b],
        J = act[b + 1],
        K = act[b + 2],
        S = act[b + 3];
      for (let k = K; k < K + BK && k < nz - 1; k++)
        for (let j = J; j < J + BK && j < ny - 1; j++)
          for (let i = I; i < I + BK && i < nx - 1; i++) {
            const a = at(i, j, k),
              f = [
                Fd[a],
                Fd[a + 1],
                Fd[a + sx],
                Fd[a + sx + 1],
                Fd[a + sy],
                Fd[a + sy + 1],
                Fd[a + sy + sx],
                Fd[a + sy + sx + 1],
              ];
            let m = 0;
            for (let t = 0; t < 8; t++) if (f[t] < 0) m |= 1 << t;
            if (m === 0 || m === 255 || nv >= CAP) continue;
            let x = 0,
              y = 0,
              z = 0,
              c = 0;
            for (let t = 0; t < 12; t++) {
              const u = EDGE[t][0],
                w = EDGE[t][1];
              if (((m >> u) & 1) === ((m >> w) & 1)) continue;
              const s = f[u] / (f[u] - f[w]);
              x += (u & 1) + s * ((w & 1) - (u & 1));
              y += ((u >> 1) & 1) + s * (((w >> 1) & 1) - ((u >> 1) & 1));
              z += (u >> 2) + s * ((w >> 2) - (u >> 2));
              c++;
            }
            x = lo[0] + (i + x / c) * h;
            y = lo[1] + (j + y / c) * h;
            z = lo[2] + (k + z / c) * h;
            const e = h * 0.6,
              F0 = field(S, x, y, z);
            let gx = field(S, x + e, y, z) - F0,
              gy = field(S, x, y + e, z) - F0,
              gz = field(S, x, y, z + e) - F0;
            const gl = Math.hypot(gx, gy, gz) || 1;
            gx /= gl;
            gy /= gl;
            gz /= gl;
            let best = 9,
              next = 9,
              bx = 0,
              by = 0,
              bz = 0;
            for (const o of S) {
              if (o.cut) continue;
              o.d = prim(o, x, y, z);
              if (o.d < best) {
                next = best;
                best = o.d;
                const q = P.indexOf(o) * 3.7;
                bx = lx + q;
                by = ly + q;
                bz = lz + q;
              } else if (o.d < next) next = o.d;
            }
            let cr = 0,
              cg = 0,
              cb = 0,
              cw = 0,
              w = 0,
              hw = 0;
            const sh = Math.max(h * 0.3, 0.007 + l.melt * 0.12);
            for (const o of S) {
              if (o.cut) continue;
              const g = Math.exp(-(o.d - best) / sh);
              cr += o.c[0] * g;
              cg += o.c[1] * g;
              cb += o.c[2] * g;
              cw += o.c[3] * g;
              w += g;
              if (o.hd) hw += g;
            }
            const ao = clamp(
              0.35 +
                0.65 *
                  ((look(x + gx * 0.14, y + gy * 0.14, z + gz * 0.14) / 0.14) * 0.6 +
                    (look(x + gx * 0.3, y + gy * 0.3, z + gz * 0.3) / 0.3) * 0.4),
              0,
              1,
            );
            let s = 1;
            for (let t = 0.1; t < 1; t *= 1.6)
              s = Math.min(
                s,
                0.5 + (0.5 * look(x + gx * 0.06 + L[0] * t, y + gy * 0.06 + L[1] * t, z + gz * 0.06 + L[2] * t)) / (0.16 * t),
              );
            s = ease(s);
            const v = nv * 17;
            V[v] = x;
            V[v + 1] = y;
            V[v + 2] = z;
            V[v + 3] = gx;
            V[v + 4] = gy;
            V[v + 5] = gz;
            V[v + 6] = cr / w;
            V[v + 7] = cg / w;
            V[v + 8] = cb / w;
            V[v + 9] = cw / w;
            V[v + 10] = bx;
            V[v + 11] = by;
            V[v + 12] = bz;
            V[v + 13] = 0.5 + 0.5 * ease((next - best) / 0.05);
            V[v + 14] = ao;
            V[v + 15] = s;
            V[v + 16] = hw / w;
            Vi[a] = nv++;
          }
    }
    for (let b = 0; b < act.length; b += 4) {
      const I = act[b],
        J = act[b + 1],
        K = act[b + 2];
      for (let k = Math.max(1, K); k < K + BK && k < nz - 1; k++)
        for (let j = Math.max(1, J); j < J + BK && j < ny - 1; j++)
          for (let i = Math.max(1, I); i < I + BK && i < nx - 1; i++) {
            const a = at(i, j, k),
              s0 = Fd[a] < 0;
            for (const [d, u, w] of [
              [1, sx, sy],
              [sx, sy, 1],
              [sy, 1, sx],
            ])
              if (Fd[a + d] < 0 !== s0) {
                const p = Vi[a],
                  q = Vi[a - u],
                  r = Vi[a - u - w],
                  t = Vi[a - w];
                if (p < 0 || q < 0 || r < 0 || t < 0 || ni > IX.length - 6) continue;
                IX[ni++] = p;
                IX[ni++] = q;
                IX[ni++] = r;
                IX[ni++] = p;
                IX[ni++] = r;
                IX[ni++] = t;
              }
          }
    }
    OUT.nv = nv;
    OUT.ni = ni;
    OUT.foot = [(lo[0] + hi[0]) / 2, (hi[0] - lo[0]) / 2, lo[1], (hi[2] - lo[2]) / 2];
    return OUT;
  }
  // A figure on a skeleton needs pressing only once. Every point remembers the lumps it belongs to, and where on them, and
  // rides along when they move: thirty poses a second on a screen that can press five. Shapes still press as they melt.
  const parts = (l) =>
    l.s.map((o) => {
      const v = o.v,
        p = l.posed(o);
      return {
        c: p.slice(0, 3),
        m: turn3(p.slice(3)),
        e: [0, 1, 2].map((j) => Math.max(0, v[7 + j]) + Math.max(0.001, v[13])),
        h: Math.max(1e-4, v[8]),
        bow: v[15] > 0.5 ? v[20] : 0,
        stick: v[15] > 0.5,
        cos: Math.cos(o.p.roll || 0),
        sin: Math.sin(o.p.roll || 0),
        r: Math.max(0.001, v[13]),
        r2: Math.max(0.001, v[14]),
        ink: [Math.max(0, v[10]), Math.max(0, v[11]), Math.max(0, v[12]), clamp(v[18], 0, 1)],
      };
    });
  const turn3 = (q) => {
    const a = qr(q, X),
      b = qr(q, Y),
      c = qr(q, Z);
    return [a[0], b[0], c[0], a[1], b[1], c[1], a[2], b[2], c[2]];
  };
  function bindTo(l, G) {
    if (!l.on) l.step(0.001);
    const M = press(l, G),
      v = M.v.slice(0, M.nv * 17),
      P = parts(l),
      N = M.nv,
      id = new Uint8Array(N * 3),
      w = new Float32Array(N * 3),
      at = new Float32Array(N * 18),
      nn = P.length;
    // each point, and a second one just above it along the normal, written down in the terms of the lump it sits on
    const into = (o, x, y, z, out, k) => {
      const d0 = x - o.c[0],
        d1 = y - o.c[1],
        d2 = z - o.c[2],
        m = o.m,
        a = m[0] * d0 + m[3] * d1 + m[6] * d2,
        b = m[1] * d0 + m[4] * d1 + m[7] * d2,
        c = m[2] * d0 + m[5] * d1 + m[8] * d2;
      if (o.stick) {
        const q = arc(o.h, o.bow),
          X1 = a * q.s - q.cx,
          t = Math.atan2(b, X1),
          over = Math.max(0, Math.abs(t) - q.A),
          cl = Math.max(-q.A, Math.min(q.A, t)),
          ex = X1 - q.R * Math.cos(cl),
          ey = b - q.R * Math.sin(cl);
        const n = (ex * Math.cos(cl) + ey * Math.sin(cl)) * q.s;
        out[k] = n * o.cos + c * o.sin;
        out[k + 1] = cl / q.A + (over ? Math.sign(t) * (4 + Math.abs(-ex * Math.sin(cl) + ey * Math.cos(cl))) : 0);
        out[k + 2] = c * o.cos - n * o.sin;
      } else {
        out[k] = a / o.e[0];
        out[k + 1] = b / o.e[1];
        out[k + 2] = c / o.e[2];
      }
    };
    const D = (o) => o,
      dist1 = (o, x, y, z) => {
        const t = [0, 0, 0];
        into(o, x, y, z, t, 0);
        if (o.stick) {
          const over = Math.abs(t[1]) > 3 ? Math.abs(t[1]) - 5 : 0,
            u = clamp((Math.abs(t[1]) > 3 ? Math.sign(t[1]) : t[1]) * 0.5 + 0.5, 0, 1);
          return Math.hypot(t[0], t[2], Math.max(0, over)) - lerp(o.r, o.r2, u);
        }
        const k0 = Math.hypot(...t),
          k1 = Math.hypot(t[0] / o.e[0], t[1] / o.e[1], t[2] / o.e[2]);
        return (k0 * (k0 - 1)) / Math.max(k1, 1e-4);
      };
    for (let i = 0; i < N; i++) {
      const k = i * 17,
        x = v[k],
        y = v[k + 1],
        z = v[k + 2],
        ds = P.map((o, j) => [dist1(o, x, y, z), j])
          .sort((a, b) => a[0] - b[0])
          .slice(0, 3);
      let sum = 0;
      ds.forEach(([d, j], n) => {
        const g = Math.exp(-(d - ds[0][0]) / 0.03);
        id[i * 3 + n] = j;
        w[i * 3 + n] = g < 0.02 ? 0 : g;
        sum += g < 0.02 ? 0 : g;
        into(P[j], x, y, z, at, i * 18 + n * 6);
        into(P[j], x + v[k + 3] * 0.01, y + v[k + 4] * 0.01, z + v[k + 5] * 0.01, at, i * 18 + n * 6 + 3);
      });
      for (let n = 0; n < 3; n++) w[i * 3 + n] /= sum;
    }
    return { v, v0: v.slice(), inks: P.map((o) => o.ink), dyed: false, ix: M.ix.slice(0, M.ni), nv: N, ni: M.ni, id, w, at, n: nn, foot: M.foot };
  }
  function ride(b, l) {
    // move the pressed points to where the lumps are now
    const P = parts(l),
      v = b.v;
    for (const o of P)
      if (o.stick) {
        o.q = arc(o.h, o.bow);
      }
    const o3 = [0, 0, 0];
    let lo = 9,
      xl = 9,
      xh = -9,
      zl = 9,
      zh = -9;
    const out = (o, a, k) => {
      let x = a[k],
        y = a[k + 1],
        z = a[k + 2];
      if (o.stick) {
        const n = x * o.cos - z * o.sin;
        z = x * o.sin + z * o.cos;
        x = n;
        const q = o.q;
        let u = y,
          over = 0;
        if (u > 3 || u < -3) {
          const s = u < 0 ? -1 : 1;
          over = u - s * 5;
          u = s;
        }
        const t = u * q.A,
          c = Math.cos(t),
          s = Math.sin(t),
          R = q.R + x * q.s;
        x = (q.cx + R * c - over * s) * q.s;
        y = R * s + over * c;
      } else {
        x *= o.e[0];
        y *= o.e[1];
        z *= o.e[2];
      }
      const m = o.m;
      o3[0] = m[0] * x + m[1] * y + m[2] * z + o.c[0];
      o3[1] = m[3] * x + m[4] * y + m[5] * z + o.c[1];
      o3[2] = m[6] * x + m[7] * y + m[8] * z + o.c[2];
    };
    for (let i = 0; i < b.nv; i++) {
      let x = 0,
        y = 0,
        z = 0,
        a = 0,
        c = 0,
        d = 0;
      for (let n = 0; n < 3; n++) {
        const w = b.w[i * 3 + n];
        if (!w) continue;
        const o = P[b.id[i * 3 + n]],
          k = i * 18 + n * 6;
        out(o, b.at, k);
        const px = o3[0],
          py = o3[1],
          pz = o3[2];
        x += px * w;
        y += py * w;
        z += pz * w;
        out(o, b.at, k + 3);
        a += (o3[0] - px) * w;
        c += (o3[1] - py) * w;
        d += (o3[2] - pz) * w;
      }
      const g = Math.sqrt(a * a + c * c + d * d) || 1,
        k = i * 17;
      v[k] = x;
      v[k + 1] = y;
      v[k + 2] = z;
      v[k + 3] = a / g;
      v[k + 4] = c / g;
      v[k + 5] = d / g;
      if (y < lo) lo = y;
      if (x < xl) xl = x;
      if (x > xh) xh = x;
      if (z < zl) zl = z;
      if (z > zh) zh = z;
    }
    // a lump that changed colour since it was pressed takes its points along
    const dye = P.map((o, j) => o.ink.map((c, i) => c - b.inks[j][i])),
      dyed = dye.some((d) => d.some((c) => Math.abs(c) > 0.004));
    if (dyed || b.dyed)
      for (let i = 0; i < b.nv; i++)
        for (let q = 0; q < 4; q++) {
          let c = b.v0[i * 17 + 6 + q];
          for (let n = 0; n < 3; n++) c += b.w[i * 3 + n] * dye[b.id[i * 3 + n]][q];
          v[i * 17 + 6 + q] = c;
        }
    b.dyed = dyed;
    b.foot = [(xl + xh) / 2, (xh - xl) / 2, lo - 0.06, (zh - zl) / 2];
    return b;
  }
  const EDGE = [];
  for (let a = 0; a < 8; a++) for (const b of [1, 2, 4]) if (!(a & b)) EDGE.push([a, a | b]);
  function mesher(canvas) {
    // each weak screen has one Edward, so he draws straight to its canvas
    const g = canvas.getContext("webgl2", { alpha: true, antialias: true, preserveDrawingBuffer: true });
    if (!g) throw Error("This browser has no WebGL 2.");
    const mk = (vs, fs) => {
      const p = g.createProgram();
      for (const [t, s] of [
        [g.VERTEX_SHADER, vs],
        [g.FRAGMENT_SHADER, fs],
      ]) {
        const x = g.createShader(t);
        g.shaderSource(x, s);
        g.compileShader(x);
        if (!g.getShaderParameter(x, g.COMPILE_STATUS)) throw Error(g.getShaderInfoLog(x));
        g.attachShader(p, x);
      }
      ["p", "n", "c", "l", "e"].forEach((n, i) => g.bindAttribLocation(p, i, n));
      g.linkProgram(p);
      if (!g.getProgramParameter(p, g.LINK_STATUS)) throw Error(g.getProgramInfoLog(p) || "link");
      return { p, U: new Proxy({}, { get: (o, k) => (k in o ? o[k] : (o[k] = g.getUniformLocation(p, k))) }) };
    };
    const M = mk(MV, MF()),
      S = mk(
        "#version 300 es\nin vec3 p;uniform vec4 R;out vec2 u;void main(){u=p.xy;gl_Position=vec4(R.xy+p.xy*R.zw,.99,1);}",
        "#version 300 es\nprecision mediump float;in vec2 u;uniform float K;out vec4 o;void main(){float d=length(u);float a=K*(.36*exp(-d*d*6.)+.14*exp(-d*d*2.))*smoothstep(1.,.7,d);o=vec4(.05,.08,.1,1)*a;}",
      );
    const vao = [0, 1].map(() => g.createVertexArray()),
      vb = [0, 1].map(() => g.createBuffer()),
      ib = [0, 1].map(() => g.createBuffer()),
      bind = (i) => {
        g.bindVertexArray(vao[i]);
        g.bindBuffer(g.ARRAY_BUFFER, vb[i]);
        let o = 0;
        [3, 3, 4, 4, 3].forEach((n, a) => {
          g.enableVertexAttribArray(a);
          g.vertexAttribPointer(a, n, g.FLOAT, false, 68, o);
          o += n * 4;
        });
        g.bindBuffer(g.ELEMENT_ARRAY_BUFFER, ib[i]);
      };
    bind(0);
    bind(1);
    let first = 0;
    // His visor, once at size 1: each point and its normal. A picture only turns, sizes and places them.
    const VA = 40,
      VB = 20,
      VN = (VA + 1) * (VB + 1),
      unit = new Float64Array(VN * 6),
      VV = new Float32Array(VN * 17),
      VI = [];
    for (let j = 0, k = 0; j <= VB; j++)
      for (let i = 0; i <= VA; i++, k++) {
        const t = (i / VA) * TAU,
          u = ((j / VB) * Math.PI) / 2,
          dx = Math.cos(t) * Math.sin(u),
          dy = Math.sin(t) * Math.sin(u),
          dz = Math.cos(u),
          r = Math.hypot((dx ** 4 + dy ** 4) ** 0.25, dz),
          x = dx / r,
          y = dy / r,
          z = dz / r,
          m = (x ** 4 + y ** 4) ** 0.25 || 1e-6;
        unit.set([x * 0.545, y * 0.37, z * 0.2 - 0.1, ...norm([x ** 3 / m ** 2 / 0.545, y ** 3 / m ** 2 / 0.37, z / 0.2])], k * 6);
        VV.set([1, 1, 1, 0], k * 17 + 13);
        if (i < VA && j < VB) VI.push(k, k + 1, k + VA + 1, k + 1, k + VA + 2, k + VA + 1);
      }
    g.bindVertexArray(vao[1]);
    g.bufferData(g.ELEMENT_ARRAY_BUFFER, new Uint32Array(VI), g.STATIC_DRAW);
    const visor = (F, q, glass) => {
      const s = F[3] * glass,
        A = qr(q, [1, 0, 0]),
        B = qr(q, [0, 1, 0]),
        C = qr(q, [0, 0, 1]);
      for (let i = 0; i < VN; i++)
        for (let n = 0; n < 3; n++) {
          const k = i * 6;
          VV[i * 17 + n] = (A[n] * unit[k] + B[n] * unit[k + 1] + C[n] * unit[k + 2]) * s + F[n];
          VV[i * 17 + 3 + n] = A[n] * unit[k + 3] + B[n] * unit[k + 4] + C[n] * unit[k + 5];
        }
      return VV;
    };
    let nv = 0;
    return {
      press: 0,
      draw(l, o = {}) {
        const d = o.scale || Math.min(2, devicePixelRatio || 1),
          w = Math.round((canvas.clientWidth || canvas.width) * d),
          h = Math.round((canvas.clientHeight || canvas.height) * d),
          s = o.cover ? Math.max(w, h) : Math.min(w, h);
        if (canvas.width !== w || canvas.height !== h) {
          canvas.width = w;
          canvas.height = h;
        }
        const t0 = performance.now(),
          m = o.bound ? ride(o.bound, l) : o.hold && OUT.nv ? OUT : press(l, o.grid || 40);
        this.press = performance.now() - t0;
        this.verts = m.nv;
        const breath = Math.sin((l.t * TAU) / 4.6),
          sq = clamp(l.sq * (1 + breath * 0.012), 0.6, 1.5),
          f = l.face,
          span = o.span || 1.42,
          mid = o.mid ?? 1.1,
          bk =
            l.mood === "sleep" || l.mood === "happy"
              ? 0
              : l.bl < 0.12
                ? ease(l.bl / 0.12)
                : l.bl < 0.3
                  ? 1 - ease((l.bl - 0.12) / 0.18)
                  : 0,
          F = [f[0], f[1], f[2], Math.max(0, f[7]) * (1 - l.melt * (l.swap ? 0.97 : 0.25))],
          gl2 = clamp(f[8], 0, 1);
        g.viewport((w - s) >> 1, (h - s) >> 1, s, s);
        g.clearColor(0, 0, 0, 0);
        g.clear(g.COLOR_BUFFER_BIT | g.DEPTH_BUFFER_BIT);
        g.enable(g.DEPTH_TEST);
        g.enable(g.BLEND);
        g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA);
        if (!(o.hold && this.held)) {
          g.bindVertexArray(vao[0]);
          g.bindBuffer(g.ARRAY_BUFFER, vb[0]);
          g.bufferData(g.ARRAY_BUFFER, m.v.subarray(0, m.nv * 17), g.DYNAMIC_DRAW);
          // a bound skin keeps its triangles: only its points move
          if (!o.bound || this.skin !== m) g.bufferData(g.ELEMENT_ARRAY_BUFFER, m.ix.subarray(0, m.ni), g.DYNAMIC_DRAW);
          this.skin = o.bound ? m : null;
          this.held = 1;
        }
        if (gl2 > 0.02 && F[3] > 0.02) {
          g.bindVertexArray(vao[1]);
          g.bindBuffer(g.ARRAY_BUFFER, vb[1]);
          g.bufferData(g.ARRAY_BUFFER, visor(F, f.slice(3, 7), gl2), g.DYNAMIC_DRAW);
          nv = VI.length;
        } else nv = 0;
        const gy = m.foot[2] * sq + l.whole[1],
          tl = l.view[1] * D;
        g.useProgram(S.p);
        g.disable(g.DEPTH_TEST);
        g.bindVertexArray(vao[0]);
        if (!first) {
          first = g.createVertexArray();
          g.bindVertexArray(first);
          g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer());
          g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 0, 1, -1, 0, -1, 1, 0, 1, 1, 0]), g.STATIC_DRAW);
          g.enableVertexAttribArray(0);
          g.vertexAttribPointer(0, 3, g.FLOAT, false, 0, 0);
        }
        g.bindVertexArray(first);
        g.uniform4f(
          S.U.R,
          (m.foot[0] + l.whole[0]) / span,
          (1 - Math.cos(tl) - mid) / span,
          (m.foot[1] * 1.35) / span,
          Math.max(0.09, m.foot[3] * 1.4 * Math.sin(tl)) / span,
        );
        g.uniform1f(S.U.K, (o.shadow ?? 1) * Math.exp(-Math.max(0, gy) * 2.2));
        g.drawArrays(g.TRIANGLE_STRIP, 0, 4);
        g.enable(g.DEPTH_TEST);
        const U = M.U;
        g.useProgram(M.p);
        g.uniform4f(U.W, l.whole[0], l.whole[1], l.whole[2] * D, sq);
        g.uniform4f(U.V, l.view[0] * D, l.view[1] * D, span, mid);
        g.uniform4f(U.G, ...l.grab, 0.55);
        g.uniform4f(U.PL, ...l.pull, 0);
        g.uniform4f(U.F, ...F);
        g.uniform4f(U.FQ, ...qi(f.slice(3, 7)));
        showFace(g, U, f, l.look, gl2, bk, l.view);
        g.uniform3f(U.R2, ...rgb(l.ink || (l.mood === "want" ? "amber" : "light")));
        g.uniform4f(U.FI, ...l.fin.map((v) => clamp(v, 0, 1)));
        g.uniform1f(U.IN, l.inset);
        g.uniform1f(U.PX, (2 * span) / s);
        g.uniform1f(U.LOW, o.low ? 1 : 0);
        g.uniform1i(U.VIS, 0);
        g.bindVertexArray(vao[0]);
        g.drawElements(g.TRIANGLES, m.ni, g.UNSIGNED_INT, 0);
        if (nv) {
          g.uniform1i(U.VIS, 1);
          g.bindVertexArray(vao[1]);
          g.drawElements(g.TRIANGLES, nv, g.UNSIGNED_INT, 0);
        }
      },
    };
  }
  return { read, frameQ, Lump, draw, mesher, bindTo, roomFor, COLORS, MAX, RIG, FINISH, MOODS: Object.keys(MOOD) };
})();
