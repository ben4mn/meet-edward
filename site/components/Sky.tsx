// The sky he lives under, as in his films: clay clouds by day, stars by night.

/** Two soft clay clouds, drifting a little. */
export function Clouds() {
  return (
    <div className="clouds" aria-hidden="true">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/edward/cloud-0.webp" alt="" width={320} height={176} />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/edward/cloud-1.webp" alt="" width={320} height={176} />
    </div>
  );
}

const STARS = (() => {
  let s = 20270101;
  const r = () => (s = (s * 16807) % 2147483647) / 2147483647;
  return Array.from({ length: 80 }, () => [Math.round(r() * 1000) / 10, Math.round(r() ** 1.4 * 900) / 10, Math.round((0.5 + r() ** 3 * 1.5) * 10) / 10, Math.round((0.35 + r() * 0.6) * 100) / 100]);
})();

export function Stars() {
  return (
    <svg className="stars" aria-hidden="true">
      {STARS.map(([x, y, r, o], i) => <circle key={i} cx={`${x}%`} cy={`${y}%`} r={r} opacity={o} />)}
    </svg>
  );
}

/** Words that come up one after the other, out of their own line. They rise when an ancestor has data-on. */
export function Words({ children }: { children: string }) {
  let n = 0;
  return (
    <>
      {children.split("\n").map((line, l) => (
        <span className="line" key={l}>
          {line.split(" ").map((w, i) => (
            <span key={i}>
              {i > 0 && " "}
              <span className="word"><span style={{ "--n": n++ } as React.CSSProperties}>{w}</span></span>
            </span>
          ))}
          {" "}
        </span>
      ))}
    </>
  );
}
