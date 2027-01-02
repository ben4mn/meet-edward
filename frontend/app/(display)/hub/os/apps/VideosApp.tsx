"use client";

// YouTube: search it, or put back on what was played lately. A video plays
// over the hub beside the clock and the timers (components/CanvasView.tsx).

import { useEffect, useRef, useState } from "react";
import { Play, Search } from "lucide-react";

import { LazyKeyboard } from "../../components/LazyKeyboard";
import { refreshLive } from "../../components/HubCanvas";
import { fetchVideos, playVideo } from "../../lib/hubApi";
import type { HubVideo } from "../../lib/types";
import { useStep } from "../nav";

const IDEAS = ["Weeknight dinners", "Jazz for cooking", "Lo-fi", "Dog videos", "Fireplace", "News today"];

type Found = HubVideo & { channel?: string; length?: string };

export function VideosApp() {
  const [query, setQuery] = useState("");
  const [typing, setTyping] = useState(false);
  const [draft, setDraft] = useState("");
  const [videos, setVideos] = useState<Found[] | null>(null);
  const [trouble, setTrouble] = useState<string | null>(null);
  const asked = useRef(0);
  useStep(query !== "", "YouTube", () => setQuery(""));

  useEffect(() => {
    const mine = ++asked.current;
    setVideos(null);
    setTrouble(null);
    const get: Promise<Found[]> = query
      ? fetch(`/api/hub/videos/search?q=${encodeURIComponent(query)}`, { credentials: "include" }).then(async (r) => {
          if (!r.ok) throw new Error(String(r.status));
          return (await r.json()).videos;
        })
      : fetchVideos();
    get
      .then((v) => mine === asked.current && setVideos(v))
      .catch(() => mine === asked.current && (setVideos([]), setTrouble("I couldn't reach YouTube just now.")));
  }, [query]);

  const play = async (v: Found) => {
    setTrouble(null);
    const ok = await playVideo(v.url, v.title).catch(() => false);
    if (ok) refreshLive();
    else setTrouble("I couldn't put that one on.");
  };

  return (
    <div className="os-app os-yt">
      <header className="os-head">
        {!query && <h1>YouTube</h1>}
        <button className="os-search" onClick={() => { setDraft(""); setTyping(true); }}><Search aria-hidden /> {query || "Search YouTube"}</button>
      </header>
      <div className="os-chips">{IDEAS.map((q) => <button key={q} aria-pressed={q === query} onClick={() => setQuery(q === query ? "" : q)}>{q}</button>)}</div>
      {trouble && <p className="os-dim" role="status">{trouble}</p>}
      <h2>{query ? "Results" : "Played lately"}</h2>
      <div className="os-videos" key={query}>
        {videos === null && Array.from({ length: 6 }, (_, i) => <span key={i} className="os-video-wait" />)}
        {videos?.length === 0 && !trouble && <p className="os-dim">{query ? "Nothing for that." : "What you play lands here."}</p>}
        {videos?.map((v) => (
          <button key={v.url} onClick={() => void play(v)}>
            <span className="os-thumb" style={v.thumb ? { backgroundImage: `url("${v.thumb}")` } : undefined}>
              <i><Play aria-hidden /></i>
              {v.length && <em>{v.length}</em>}
            </span>
            <b>{v.title ?? "Video"}</b>
            {v.channel && <small>{v.channel}</small>}
          </button>
        ))}
      </div>
      {typing && (
        <LazyKeyboard title="Search YouTube" value={draft} onChange={setDraft} onSubmit={() => { setQuery(draft.trim()); setTyping(false); }} onClose={() => setTyping(false)} submitLabel="Search" placeholder="how to spatchcock a chicken" />
      )}
    </div>
  );
}
