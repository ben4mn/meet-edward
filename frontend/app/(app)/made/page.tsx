"use client";

import React from "react";

// /made — the gallery of what Edward has made . Protected by the
// (app) group's AuthGuard. The gallery component owns the fetch and the
// sandboxed iframes.

import { MadeGallery } from "@/components/made/MadeGallery";

export default function MadePage() {
  return <MadeGallery />;
}
