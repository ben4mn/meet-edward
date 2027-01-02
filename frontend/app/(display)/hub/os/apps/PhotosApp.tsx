"use client";

// The album on the frame, to look through by hand. Adding, tags and deletes
// stay on the phones.

import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Play } from "lucide-react";

import { fetchPhotos, photoUrl } from "../../lib/hubApi";
import type { PhotosResponse } from "../../lib/types";
import { useStep } from "../nav";
import { useSwipe } from "../touch";
import { thumbUrl } from "../thumbs";

export function PhotosApp({ onFrame }: { onFrame: () => void }) {
  const [data, setData] = useState<PhotosResponse | null>(null);
  const [failed, setFailed] = useState(false);
  const [at, setAt] = useState<number | null>(null);
  useEffect(() => {
    fetchPhotos(1).then(setData).catch(() => setFailed(true));
  }, []);
  const list = data?.photos ?? [];
  const one = at === null ? null : list[at];
  // It opens out of its own thumbnail, then the next one comes from its side.
  const [from, setFrom] = useState("50% 50%");
  const [way, setWay] = useState(0);
  const step = (n: number) => {
    setWay(n);
    setAt((i) => (i === null ? null : (i + n + list.length) % list.length));
  };
  const { track, turn, handlers } = useSwipe<HTMLDivElement>(step);
  // The ones either side are ready before a finger brings them in.
  useEffect(() => {
    if (at === null || !data) return;
    for (const n of [1, -1]) new Image().src = photoUrl(data.photos[(at + n + data.photos.length) % data.photos.length]);
  }, [at, data]);
  useStep(one !== null, "Photos", () => setAt(null));
  return (
    <div className="os-app os-photos">
      <header className="os-head">
        <h1>Photos</h1>
        <button className="os-pill" onClick={onFrame}><Play aria-hidden /> Play them all</button>
      </header>
      {failed && <p className="os-empty">I couldn&apos;t open the album just now.</p>}
      {data && !list.length && <p className="os-empty">No photos yet. Add some from a phone.</p>}
      <div className="os-album">
        {list.map((p, i) => <button key={p} style={{ backgroundImage: `url("${thumbUrl(p)}")` }} onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); setFrom(`${r.left + r.width / 2}px ${r.top + r.height / 2}px`); setWay(0); setAt(i); }} aria-label={data?.items?.[p]?.caption || `Photo ${i + 1}`} />)}
      </div>
      {one && (
        <div className="os-lightbox" style={{ transformOrigin: from }} {...handlers}>
          <div key={one} ref={track} data-way={way || undefined} style={{ backgroundImage: `url("${photoUrl(one)}")` }} role="img" aria-label={data?.items?.[one]?.caption || "Photo"} />
          <button className="os-round" data-at="left" onClick={() => turn(-1)} aria-label="Photo before"><ChevronLeft aria-hidden /></button>
          <button className="os-round" data-at="right" onClick={() => turn(1)} aria-label="Photo after"><ChevronRight aria-hidden /></button>
          {data?.items?.[one]?.caption && <p>{data.items[one].caption}</p>}
        </div>
      )}
    </div>
  );
}
