// The toast a Today action leaves (2026-12-19: split out of
// todayModel so it is not on Today's first load — TodayView imports it with
// import() and preloads it when the page is idle; /today was at its budget).

import type { Answered } from "@/lib/answerQuestion";
import type { Question } from "@/lib/questions";
import { approvalFor, needHref, needTitle, type TodayAction, type TodayNeed } from "./todayModel";

const CARE_LOG = /^\/api\/hub\/care\/[^/]+\/log$/;

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

export interface Receipt {
  title: string;
  body?: string;
  tone: "ok" | "neutral" | "edward" | "bad";
  /** Where "Open" goes, when the receipt needs the owner to look. */
  open?: string;
}

/** A send tool's own words for a delivery (services/graph/tools.py looks_delivered). */
const SENT_TEXT = /^(iMessage sent|SMS sent|WhatsApp sent|Sent via iMessage|Email sent|Mail sent|Message sent)\b/i;
const FAILURE_PREFIX = /^(Tool error:|Unknown tool:|BLOCKED:?|Error:)\s*/i;
const FAILURE_TEXT = /^(Tool error|Unknown tool|BLOCKED|Error|Failed|Could not|Couldn't|Cannot|Can't)\b/i;

function firstLine(text: string, max = 140): string {
  let line = (text.split(/\r?\n/)[0] ?? "").replace(FAILURE_PREFIX, "").trim();
  if (line.length > max) line = line.slice(0, max - 1).trimEnd() + "…";
  return line ? line[0].toUpperCase() + line.slice(1) : "";
}

/** What POST /api/approvals/{id} said about the send it ran: delivered,
 *  not delivered, or unknown (null). `delivered` when the backend sends it;
 *  otherwise the tool's own words decide, and only a send's "… sent" is a
 *  delivery. */
function approvedOutcome(result: unknown, isMessage: boolean): { delivered: boolean | null; text: string } {
  if (!isObj(result)) return { delivered: null, text: "" };
  const text = typeof result.result_text === "string" ? result.result_text.trim() : "";
  if (typeof result.delivered === "boolean") return { delivered: result.delivered, text };
  if (!text) return { delivered: null, text };
  if (SENT_TEXT.test(text)) return { delivered: true, text };
  if (isMessage || FAILURE_TEXT.test(text)) return { delivered: false, text };
  return { delivered: true, text };
}

/** A question answered from its card: what he picked, and the chat Edward is
 *  at work on it in. One he had answered elsewhere says that answer. */
export function answeredReceipt(ask: Question, done: Answered): Receipt {
  const picked = done.answer.choice === null ? undefined : ask.choices[done.answer.choice];
  return {
    title: picked ? `You picked ${picked.label}` : "Got your answer",
    body: done.already ? "You'd already answered this one." : "I'm on it. It's under You and me.",
    tone: "ok",
    ...(done.thread ? { open: `/chat?c=${encodeURIComponent(done.thread)}` } : {}),
  };
}

/** The toast after an action went through: what happened, in plain words.
 *  A held send is "Sent" only when the server says it was delivered
 *  (the approve POST is a 200 even when the send failed). */
export function receiptFor(need: TodayNeed, a: TodayAction, result?: unknown): Receipt {
  if (need.kind === "approval") {
    const preview = approvalFor(need);
    const who = preview.recipient;
    if (a.id === "approve") {
      const open = needHref(need);
      const { delivered, text } = approvedOutcome(result, preview.channel !== null);
      if (delivered === true) return { title: who ? `Sent to ${who}` : "Sent", tone: "ok" };
      if (delivered === false) {
        const why = firstLine(text);
        return {
          title: who ? `Couldn't send to ${who}` : "That didn't go through",
          ...(why ? { body: why } : {}),
          tone: "bad",
          open,
        };
      }
      return { title: "I couldn't confirm it went", body: "Open the thread to check.", tone: "neutral", open };
    }
    if (a.id === "deny") return who ? { title: "Not sent", body: `${who} won't get it.`, tone: "neutral" } : { title: "Not sent", tone: "neutral" };
  }
  if (need.kind === "dose" && CARE_LOG.test(a.url)) return { title: "Logged", body: need.title, tone: "ok" };
  if (a.id === "snooze") return { title: "Snoozed until morning", body: need.title, tone: "neutral" };
  if (a.id === "done" || a.id === "dismiss") return { title: "Done", body: needTitle(need), tone: "neutral" };
  return { title: a.label || "Done", body: needTitle(need), tone: "neutral" };
}
