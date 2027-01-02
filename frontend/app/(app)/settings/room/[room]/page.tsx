"use client";

// One of Edward's five rooms: one breadcrumb back to Edward, an intro line,
// the room's live view, then its panels as rows.
//   Mind      → his own page + his last wakes (then how his work shows in chat)
//   Memory    → "What does he have on…" across everything he keeps
//   Attention → what waits on the owner, what he watches for, what reached the phone
//   Work      → the coding sessions (his and the owner's), Fuel (today's
//               spend) and what he did on his own
//   House     → the machine's health
//
// For the phone: the Work room's timeline shows 6 rows (then "Show more", or My
// journal) — 25 buried the room's settings rows ~6,000 px down — and its Calls
// row says how much calling is left.
//
// The Work
// room leads with Calls — his phone and the calling left — above the
// sessions, instead of only as a row below everything else.

import React from "react";
import { notFound } from "next/navigation";
import { ROOMS, type RoomId } from "@/components/settings/settingsRooms";
import { itemsInRoom } from "@/components/settings/settingsIndex";
import {
  Breadcrumb,
  PageHeader,
  PageSection,
  SettingsColumn,
} from "@/components/settings/SettingsPageFrame";
import { KnowledgeSearch } from "@/components/settings/KnowledgeSearch";
import { ActivityTimeline } from "@/components/settings/ActivityTimeline";
import { FuelCard } from "@/components/settings/FuelCard";
import { HouseVitals } from "@/components/settings/HouseVitals";
import { MindRoomView } from "@/components/settings/MindRoomView";
import { AttentionRoomView } from "@/components/settings/AttentionRoomView";
import { WorkPrefControl } from "@/components/chat/WorkPrefControl";
import { Phone, Target } from "lucide-react";
import { Card, Row } from "@/components/ui";
import { Pulse } from "@/components/ui/Pulse";
import { lazyComponent } from "@/lib/lazyComponent";
import { useUserTimezone } from "@/lib/useTimezone";
import { useCallingLine, type CallingLine } from "@/components/settings/useCallingLine";
import { useWorkingOnLine, type WorkingOnLine } from "@/components/settings/useWorkingOnLine";

// The coding sessions are their own chunk: the room's first load
// never carries them (bundle budgets), and the fetch starts at once.
type SessionsProps = { openRef?: string | null };
function SessionsWait() {
  return <Pulse center label="Looking at the sessions" />;
}
const SessionsView = lazyComponent<SessionsProps>(
  () => import("@/components/settings/SessionsView").then((m) => m.default),
  SessionsWait,
);

const INTRO: Record<RoomId, string> = {
  mind: "What's on my mind, what I mean to do, and what I think with.",
  memory:
    "Everything I remember, the pages and files I keep, and the data I've gathered.",
  attention:
    "What I'm watching for, what's waiting on you, and how I reach you.",
  work: "What I'm working on, my phone calls, the coding sessions you and I have running, what I did on my own, and how much fuel is left.",
  house: "The Mac I run on, and the household around it.",
};

function LiveView({
  room,
  query,
  session,
  calling,
  workingOn,
}: {
  room: RoomId;
  query: string;
  session: string | null;
  calling: CallingLine | null;
  workingOn: WorkingOnLine | null;
}) {
  switch (room) {
    case "mind":
      return (
        <>
          <MindRoomView />
          <PageSection label="In chat">
            <Card className="p-4">
              <WorkPrefControl />
            </Card>
          </PageSection>
        </>
      );
    case "memory":
      return (
        <PageSection label="Everything he keeps">
          <KnowledgeSearch initialQuery={query} />
        </PageSection>
      );
    case "attention":
      return <AttentionRoomView />;
    case "work":
      return (
        <>
          {/* What he is after over days (2026-12-20): hunts, deal watches,
              errands — their finds and his log on the Working on page. */}
          <PageSection label="Working on">
            <div className="rounded-lg border border-border bg-surface px-3 shadow-e1">
              <Row
                href="/settings/pursuits"
                icon={<Target aria-hidden />}
                title="For you and for myself"
                detail={
                  workingOn ? (
                    <span data-working-on-line>{workingOn.line}</span>
                  ) : (
                    "What I'm hunting for and keeping up with, and what I found"
                  )
                }
              />
            </div>
          </PageSection>
          <PageSection label="Phone">
            <div className="rounded-lg border border-border bg-surface px-3 shadow-e1">
              <Row
                href="/settings/calls"
                icon={<Phone aria-hidden />}
                tone={calling?.low ? "warn" : undefined}
                title="Calls"
                detail={
                  calling ? (
                    <span data-calling-line className={calling.low ? "text-warn" : undefined}>
                      {calling.line}
                    </span>
                  ) : (
                    "Who I phoned, why, and how much calling is left"
                  )
                }
              />
            </div>
          </PageSection>
          <PageSection
            label="Coding sessions"
            action="All"
            actionHref="/settings/sessions"
          >
            <SessionsView openRef={session} />
          </PageSection>
          <PageSection label="Fuel" action="Usage" actionHref="/settings/usage">
            <FuelCard />
          </PageSection>
          <PageSection
            label="What I did"
            action="My journal"
            actionHref="/settings/journal"
          >
            <ActivityTimeline pageSize={6} />
          </PageSection>
        </>
      );
    case "house":
      return (
        <PageSection label="The machine">
          <HouseVitals />
        </PageSection>
      );
  }
}

export default function RoomPage({
  params,
  searchParams,
}: {
  params: { room: string };
  searchParams?: { q?: string | string[]; session?: string | string[] };
}) {
  const room = ROOMS.find((r) => r.id === params.room);
  if (!room) notFound();
  const q = searchParams?.q;
  const query = (Array.isArray(q) ? q[0] : q) ?? "";
  const sp = searchParams?.session;
  const session = (Array.isArray(sp) ? sp[0] : sp) ?? null;
  const items = itemsInRoom(room.id);
  const tz = useUserTimezone();
  const calling = useCallingLine(room.id === "work", tz || undefined);
  const workingOn = useWorkingOnLine(room.id === "work");

  return (
    <SettingsColumn>
      <Breadcrumb href="/settings">Edward</Breadcrumb>
      <PageHeader title={room.label} description={INTRO[room.id]} />

      {/* Two panes from 560 px to the md rail (the open Duo): the room's
          settings beside its live view; one column on a phone. */}
      <div className="settings-wide-split fold-open-split">
        <div className="settings-wide-main">
          <LiveView room={room.id} query={query} session={session} calling={calling} workingOn={workingOn} />
        </div>

        <PageSection label="Settings" className="settings-wide-aside">
          <div className="rounded-lg border border-border bg-surface px-3 shadow-e1">
            <ul aria-label={`Settings in ${room.label}`}>
              {items.map((item) => {
                const Icon = item.icon;
                return (
                  <li
                    key={item.slug}
                    className="border-b border-border last:border-b-0 [&>a]:border-b-0"
                  >
                    <Row
                      href={`/settings/${item.slug}`}
                      icon={<Icon aria-hidden />}
                      title={item.title}
                      detail={item.description}
                    />
                  </li>
                );
              })}
            </ul>
          </div>
        </PageSection>
      </div>
    </SettingsColumn>
  );
}
