"use client";

import { useRef, useState } from "react";

/** A film or a clip: its picture and a play button until someone wants it, then the plain player with sound. */
export function Player({ src, poster, title, length, captions, width, height }: { src: string; poster: string; title: string; length: string; captions?: string; width: number; height: number }) {
  const video = useRef<HTMLVideoElement>(null);
  const [on, setOn] = useState(false);
  const play = () => {
    setOn(true);
    document.querySelectorAll("video").forEach((v) => v !== video.current && v.pause());
    void video.current?.play().catch(() => {});
    video.current?.focus();
  };
  return (
    <div className="player" style={{ aspectRatio: `${width} / ${height}` }}>
      <video ref={video} controls={on} playsInline preload="none" poster={poster} width={width} height={height} aria-label={title}>
        <source src={src} type="video/mp4" />
        {captions && <track kind="captions" src={captions} srcLang="en" label="English" />}
      </video>
      {!on && (
        <button type="button" onClick={play} aria-label={`Play ${title}, ${length}`}>
          <span><i aria-hidden="true" />{length}</span>
        </button>
      )}
    </div>
  );
}
