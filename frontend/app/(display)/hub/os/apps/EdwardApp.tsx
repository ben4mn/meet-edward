"use client";

// Edward, full size. Tap something he can do, type it, or say it.
//
// Voice is offered only when the panel says it can hear (lib/kiosk.ts): the
// kitchen Pi has no microphone today, so the keyboard is the main way in and a
// dead "I can't hear you" never shows. When it does listen, surface="hub":
// whoever is at the panel is someone in the owner's home, not necessarily the
// owner, so the backend runs those turns as `hub_voice`.

import { useCallback, useEffect, useRef, useState } from "react";
import { Keyboard, Mic } from "lucide-react";

import { lazyComponent } from "@/lib/lazyComponent";

import { HubEdward } from "../../components/HubEdward";
import { LazyKeyboard } from "../../components/LazyKeyboard";
import { setIdleHold } from "../../lib/hold";
import { askHub } from "../../lib/hubApi";
import { micProblem, probeKiosk, reportKiosk } from "../../lib/kiosk";
import { useStep } from "../nav";

const TRY = ["What's for dinner tonight?", "What's on this weekend?", "Tell us something good", "Put on some music"];

// Its own chunk (2026-09-26 perf pass): the Pi is slow to parse, and only a panel with a microphone needs it.
const ContinuousVoiceView = lazyComponent(() => import("@/components/chat/ContinuousVoiceView").then((mod) => mod.ContinuousVoiceView));

/** His answer, a word at a time. */
function Answer({ text }: { text: string }) {
  return (
    <p className="os-answer">
      {text.split(/(\s+)/).map((w, i) => (w.trim() ? <span key={i} style={{ animationDelay: `${Math.min(i * 22, 1800)}ms` }}>{w}</span> : w))}
    </p>
  );
}

export function EdwardApp() {
  const [asked, setAsked] = useState<string | null>(null);
  const [answer, setAnswer] = useState<string | null>(null);
  const [telling, setTelling] = useState(false);
  const [typing, setTyping] = useState(false);
  const [talking, setTalking] = useState(false);
  const [hears, setHears] = useState(false);
  const [draft, setDraft] = useState("");
  const thread = useRef<string | null>(null);
  const turn = useRef(0);
  const busy = asked !== null && answer === null;

  useEffect(() => {
    let alive = true;
    probeKiosk().then((r) => alive && setHears(!micProblem(r))).catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    setIdleHold("edward", busy || talking);
    return () => setIdleHold("edward", false);
  }, [busy, talking]);

  // He is telling it while the words come up, and only then.
  useEffect(() => {
    if (answer === null) return;
    setTelling(true);
    const id = window.setTimeout(() => setTelling(false), Math.min(answer.length * 8, 2000) + 400);
    return () => window.clearTimeout(id);
  }, [answer]);

  const ask = async (text: string) => {
    if (!text.trim() || busy) return;
    const mine = ++turn.current;
    setAsked(text.trim());
    setAnswer(null);
    const said = await askHub(text.trim(), thread.current)
      .then((r) => {
        thread.current = r.conversation_id;
        return r.reply;
      })
      .catch(() => "I lost the thread there. Try me again?");
    if (mine === turn.current) setAnswer(said);
  };

  const stopTalking = useCallback(() => setTalking(false), []);
  const onVoiceError = useCallback((message: string) => reportKiosk({ voice_error: message }), []);
  useStep(talking, "Edward", stopTalking);
  useStep(asked !== null && !busy && !talking, "Edward", () => {
    turn.current += 1;
    setAsked(null);
    setAnswer(null);
  });

  if (talking) {
    return (
      <div className="os-app os-talk">
        <ContinuousVoiceView surface="hub" onExitVoiceMode={stopTalking} onError={onVoiceError} />
      </div>
    );
  }

  return (
    <div className="os-app os-edward">
      <HubEdward size={400} waveKey={1} wakeMs={700} mood={busy ? "think" : telling ? "speak" : undefined} />
      <section>
        {asked ? <p className="os-asked">{asked}</p> : <h1>What can I do for you?</h1>}
        {busy && <p className="os-dots" role="status" aria-label="Thinking"><i /><i /><i /></p>}
        {answer && <Answer text={answer} />}
        {!asked && <div className="os-chips">{TRY.map((t) => <button key={t} onClick={() => void ask(t)}>{t}</button>)}</div>}
        <div className="os-row">
          <button className="os-big" data-kind="edward" disabled={busy} onClick={(e) => { e.currentTarget.blur(); setTyping(true); }}><Keyboard aria-hidden /> {asked ? "Ask something else" : "Type to Edward"}</button>
          {hears && <button className="os-big" data-kind="quiet" disabled={busy} onClick={() => setTalking(true)}><Mic aria-hidden /> Talk</button>}
        </div>
      </section>
      {typing && (
        <LazyKeyboard title="Ask Edward" value={draft} onChange={setDraft} onSubmit={() => { void ask(draft); setDraft(""); setTyping(false); }} onClose={() => setTyping(false)} submitLabel="Ask" placeholder="how long do i roast a chicken" />
      )}
    </div>
  );
}
