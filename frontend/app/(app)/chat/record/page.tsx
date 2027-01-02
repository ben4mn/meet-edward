"use client";

import React from "react";
import { useSearchParams } from "next/navigation";

import { RecordView } from "@/components/chat/RecordView";

/** /chat/record?r=wake:123 — one record of the flow that is not a conversation. */
export default function RecordPage() {
  const ref = useSearchParams().get("r") ?? "";
  return (
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain bg-primary-bg">
      <RecordView recordRef={ref} />
    </div>
  );
}
