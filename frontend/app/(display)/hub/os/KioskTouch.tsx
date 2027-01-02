"use client";

// Real touches bring a browser's own habits with them: a finger held still
// opens a menu ("Save image as…"), and a photo can be dragged off as a file.
// A kitchen panel wants neither. A mouse on a desk keeps its right click.

import { useEffect } from "react";

export function KioskTouch() {
  useEffect(() => {
    const menu = (e: Event) => {
      if ((e as PointerEvent).pointerType !== "mouse") e.preventDefault();
    };
    const lift = (e: Event) => e.preventDefault();
    window.addEventListener("contextmenu", menu);
    window.addEventListener("dragstart", lift);
    return () => {
      window.removeEventListener("contextmenu", menu);
      window.removeEventListener("dragstart", lift);
    };
  }, []);
  return null;
}
