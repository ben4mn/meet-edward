"use client";

// The card's chunk, for the two first loads that must not carry it (Today,
// /chat): fetched at once on the client, so it is there by the time a card
// draws; until then a quiet space of its height holds the place.

import React from "react";
import { lazyComponent } from "@/lib/lazyComponent";
import type { QuestionCardProps } from "./QuestionCard";

function Space({ question }: QuestionCardProps) {
  return <div aria-hidden style={{ height: Math.max(1, question.choices.length) * 60 + 44 }} />;
}

export const QuestionCard = lazyComponent<QuestionCardProps>(() => import("./QuestionCard").then((m) => m.QuestionCard), Space);
if (typeof window !== "undefined") void QuestionCard.preload().catch(() => { /* retried at the next mount */ });
