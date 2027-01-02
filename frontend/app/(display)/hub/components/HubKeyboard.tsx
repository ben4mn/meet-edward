"use client";

// An on-screen keyboard for the kiosk. The Pi has no keyboard and Chromium's
// kiosk mode brings none up, so the grocery list's "add" box was a box nobody
// could type in. Big keys, lower case (a shopping list does not need capitals),
// one row of digits, and the words being typed shown large above it.

import { useEffect, useRef } from "react";
import { ChevronLeft, Delete } from "lucide-react";

import { setIdleHold } from "../lib/hold";

const ROWS = ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm,'"];

export function HubKeyboard({
  title,
  value,
  onChange,
  onSubmit,
  onClose,
  submitLabel = "Add",
  placeholder,
  children,
}: {
  title: string;
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onClose: () => void;
  submitLabel?: string;
  placeholder?: string;
  /** Extra controls above the keys (who a note is for). */
  children?: React.ReactNode;
}) {
  // Half a word typed is not idleness.
  useEffect(() => {
    setIdleHold("keyboard", true);
    return () => setIdleHold("keyboard", false);
  }, []);

  // A real keyboard (the harness, a desk) still works.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "Enter") onSubmit();
      else if (e.key === "Backspace") onChange(value.slice(0, -1));
      else if (e.key.length === 1 && !e.metaKey && !e.ctrlKey) onChange(value + e.key);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [value, onChange, onSubmit, onClose]);

  // A key answers the finger going down, not coming up: two thumbs overlap,
  // and a touch that starts under another one never becomes a click. A click
  // with no pointer behind it (detail 0) is a keyboard or a screen reader.
  const press = (ch: string) => ({
    onPointerDown: () => onChange(value + ch),
    onClick: (e: React.MouseEvent) => e.detail === 0 && onChange(value + ch),
  });

  // Delete, held down, keeps going.
  const latest = useRef({ value, onChange });
  latest.current = { value, onChange };
  const holding = useRef<number | null>(null);
  const cut = () => latest.current.onChange(latest.current.value.slice(0, -1));
  const letGo = () => {
    if (holding.current !== null) window.clearTimeout(holding.current);
    holding.current = null;
  };
  useEffect(() => letGo, []);
  const hold = (ms: number) => {
    letGo();
    holding.current = window.setTimeout(() => {
      cut();
      hold(80);
    }, ms);
  };

  return (
    <div className="hub-kb-scrim" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="hub-kb" role="dialog" aria-label={title}>
        <div className="hub-kb-head">
          <button className="hub-kb-cancel" onClick={onClose}>
            <ChevronLeft aria-hidden /> Cancel
          </button>
          <span className="hub-kb-title">{title}</span>
        </div>
        <div className="hub-kb-field" data-empty={!value}>
          {value || placeholder}
          <span className="hub-kb-caret" aria-hidden />
        </div>
        {children}
        <div className="hub-kb-keys">
          {ROWS.map((row, i) => (
            <div className="hub-kb-row" key={row} data-row={i}>
              {row.split("").map((ch) => (
                <button key={ch} className="hub-kb-key" {...press(ch)}>
                  {ch}
                </button>
              ))}
              {i === 3 && (
                <button className="hub-kb-key hub-kb-wide" onPointerDown={() => { cut(); hold(450); }} onPointerUp={letGo} onPointerCancel={letGo} onPointerLeave={letGo} onClick={(e) => e.detail === 0 && cut()} aria-label="Delete">
                  <Delete aria-hidden />
                </button>
              )}
            </div>
          ))}
          <div className="hub-kb-row">
            <button className="hub-kb-key hub-kb-space" {...press(" ")}>
              space
            </button>
            <button className="hub-kb-key hub-kb-submit" onClick={onSubmit} disabled={!value.trim()}>
              {submitLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
