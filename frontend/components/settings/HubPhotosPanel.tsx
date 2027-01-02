"use client";

// Settings → House → Hub photos (2026-09-26; rebuilt 2026-11-09).
//
// The album the kitchen screen plays. The whole of it is the shared album
// (components/album/AlbumManager.tsx), pointed here at /api/hub: add photos (one per request, and a new build's
// reload waits for the batch), tap one to see it whole, arrange, tag, and
// set how the slideshow plays.

import React from "react";
import { AlbumManager } from "@/components/album/AlbumManager";
import { redirectToLogin } from "@/lib/authSession";

export interface HubPhotosPanelProps {
  isExpanded?: boolean;
  hideHeader?: boolean;
}

export function HubPhotosPanel(_props: HubPhotosPanelProps = {}) {
  return <AlbumManager apiBase="/api/hub" onUnauthorized={redirectToLogin} />;
}
