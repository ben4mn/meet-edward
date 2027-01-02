"use client";

// A question of Edward's, answered where it stands: the choices as buttons a
// thumb can hit, the one he would take marked in his colour with its reason,
// "Something else…" for words of the owner's own. The same card on Today, on the
// task's page and under the message in the chat; what is asked stands above it,
// in that place's own type. The rules are lib/questions.ts and
// lib/answerQuestion.ts. Its own chunk (./index.ts):
// neither Today's nor /chat's first load carries it.

import React, { useEffect, useId, useRef, useState } from "react";
import { ArrowUp, Check } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Pulse } from "@/components/ui/Pulse";
import { useMediaQuery } from "@/components/ui/motion";
import { answeredLine, answerQuestion, pickLine, replyWords, type Answered, type Reply } from "@/lib/answerQuestion";
import { enterKeyHintFor, enterKeyIntent } from "@/lib/composerAction";
import { shownQuestion, useAnswers, type Question } from "@/lib/questions";
import { cn } from "@/lib/utils";

export interface QuestionCardProps {
  question: Question;
  onAnswered?: (done: Answered) => void;
  /** What else can be done with the card, on the line under the choices. */
  beside?: React.ReactNode;
  className?: string;
  answer?: typeof answerQuestion;
}

const FOCUS = "focus:outline-none focus-visible:ring-2 focus-visible:ring-terminal/60";
/** scrollHeight leaves the borders out. */
const BORDERS_PX = 2;
const MAX_BOX_PX = 160;

export function QuestionCard({ question, onAnswered, beside, className, answer = answerQuestion }: QuestionCardProps) {
  useAnswers();
  const q = shownQuestion(question);
  const [going, setGoing] = useState<Reply | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [opened, setOpened] = useState(false);
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const label = useId();
  const coarse = useMediaQuery("(pointer: coarse)");

  useEffect(() => {
    if (opened) box.current?.focus();
  }, [opened]);

  // As tall as his words are at this width, up to six lines.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight + BORDERS_PX, MAX_BOX_PX)}px`;
  }, [text]);

  const said = answeredLine(q);
  if (said) {
    return (
      <p role="status" data-answered="" className={cn("relative z-[1] flex items-start gap-2 text-footnote text-text-secondary", className)}>
        <Check aria-hidden className="mt-0.5 h-3.5 w-3.5 flex-none" />
        <span className="min-w-0 break-words">{said}</span>
      </p>
    );
  }

  const send = async (reply: Reply) => {
    if (going || !replyWords(q, reply)) return;
    setGoing(reply);
    setProblem(null);
    try {
      const done = await answer(q, reply);
      if (done) onAnswered?.(done);
    } catch (e) {
      const why = e instanceof Error && e.message ? `${e.message.replace(/\.$/, "")}. ` : "";
      setProblem(`That didn't go through. ${why}Try again?`);
    }
    setGoing(null);
  };

  // Without choices the box is the way to answer; with them it waits
  // behind "Something else…".
  const boxed = opened || q.choices.length === 0;
  const typed = Boolean(going && "words" in going);
  return (
    <div className={cn("relative z-[1] space-y-2", className)}>
      {q.choices.length ? (
        <ul aria-label={q.question} className="space-y-2">
          {q.choices.map((c, i) => {
            const pick = pickLine(q, i);
            const mine = Boolean(going && "choice" in going && going.choice === i);
            return (
              <li key={i}>
                <button
                  type="button"
                  disabled={going !== null}
                  aria-busy={mine || undefined}
                  onClick={() => void send({ choice: i })}
                  className={cn(
                    "flex min-h-[44px] w-full items-center gap-3 rounded-md border bg-surface-3 px-3.5 py-2.5 text-left",
                    "transition-[transform,background-color,opacity] duration-press ease-out hover:bg-surface-elevated active:scale-[.985]",
                    FOCUS,
                    pick ? "border-terminal/60" : "border-border",
                    going && !mine && "opacity-45",
                  )}
                >
                  <span className="min-w-0 flex-1 break-words">
                    <span className="block text-callout text-text-primary">{c.label}</span>
                    {c.fact ? <span className="block text-footnote text-text-secondary">{c.fact}</span> : null}
                    {pick ? <span className="block text-footnote text-terminal-strong">{pick}</span> : null}
                  </span>
                  {mine ? <Pulse size="sm" label="Sending your answer" /> : null}
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
      {boxed ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void send({ words: text });
          }}
          className="flex items-end gap-2"
        >
          <label htmlFor={label} className="sr-only">
            Your answer
          </label>
          <textarea
            id={label}
            ref={box}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              const { key, shiftKey, metaKey, ctrlKey, keyCode } = e;
              const intent = enterKeyIntent({ key, shiftKey, metaKey, ctrlKey, keyCode, isComposing: e.nativeEvent.isComposing, coarse });
              if (intent !== "submit") return;
              e.preventDefault();
              void send({ words: text });
            }}
            rows={1}
            maxLength={4000}
            enterKeyHint={enterKeyHintFor(coarse)}
            disabled={typed}
            placeholder="Your answer"
            className={cn(
              "min-h-[44px] w-full min-w-0 flex-1 resize-none rounded-md border border-border bg-surface-3 px-3 py-2.5 text-body text-text-primary placeholder:text-text-muted",
              FOCUS,
            )}
          />
          <Button
            type="submit"
            size="icon"
            className="rounded-full"
            aria-label="Send answer"
            loading={typed}
            disabled={going !== null || !text.trim()}
          >
            {typed ? null : <ArrowUp />}
          </Button>
        </form>
      ) : null}
      {problem ? (
        <p role="alert" className="text-footnote text-bad">
          {problem}
        </p>
      ) : null}
      {!boxed || beside ? (
        <div className="flex flex-wrap gap-2">
          {boxed ? null : (
            <Button variant="ghost" disabled={going !== null} onClick={() => setOpened(true)}>
              Something else…
            </Button>
          )}
          {beside}
        </div>
      ) : null}
    </div>
  );
}
