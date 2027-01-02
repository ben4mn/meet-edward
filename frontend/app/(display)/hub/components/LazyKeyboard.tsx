"use client";

// The on-screen keyboard in its own chunk: home and the notes load
// it when someone starts writing, not on the Pi's first paint.

import { lazyComponent } from "@/lib/lazyComponent";

export const LazyKeyboard = lazyComponent(() => import("./HubKeyboard").then((mod) => mod.HubKeyboard));
