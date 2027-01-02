"use client";

// The kitchen screen's address. Everything is one page (os/HubOS.tsx);
// `?app=calendar` opens an app on it, which is how Edward, a spoken command
// or a link from a phone lands on one.

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { HubOS } from "./os/HubOS";
import { appFrom } from "./os/lib";

function Hub() {
  return <HubOS initialApp={appFrom(useSearchParams().get("app"))} />;
}

export default function HubPage() {
  return <Suspense fallback={<div className="hub-root os" />}><Hub /></Suspense>;
}
