"use client";

import { useState } from "react";
import { Check, Plus } from "lucide-react";

import { usePoll } from "../../../display/hooks/usePoll";
import { LazyKeyboard } from "../../components/LazyKeyboard";
import { groupByAisle } from "../../lib/counter";
import { addListItem, fetchLists, setListItemDone } from "../../lib/hubApi";
import type { ListsResponse } from "../../lib/types";
import { useWho } from "../../lib/useWho";

export function GroceriesApp() {
  const { who } = useWho();
  const me = who.toLowerCase();
  const [beat, setBeat] = useState(0);
  const { data } = usePoll<ListsResponse>(fetchLists, 15_000, [beat]);
  // What was just tapped, until the server's copy says the same.
  const [mine, setMine] = useState<Record<string, boolean>>({});
  const [typing, setTyping] = useState(false);
  const [draft, setDraft] = useState("");
  const name = data?.names?.[0] ?? "Groceries";
  const items = (data?.lists?.[name] ?? []).map((i) => ({ ...i, done: mine[i.id] ?? i.done }));
  const { open, done } = groupByAisle(items, data?.aisles ?? []);

  const add = async (text: string) => {
    if (!text.trim()) return;
    await addListItem(name, text.trim(), me).catch(() => {});
    setBeat((b) => b + 1);
  };
  const flip = async (id: string, to: boolean) => {
    setMine((m) => ({ ...m, [id]: to }));
    await setListItemDone(id, to, me).catch(() => setMine((m) => ({ ...m, [id]: !to })));
  };
  const row = (i: (typeof items)[number]) => (
    <button key={i.id} className="os-item" aria-pressed={i.done} onClick={() => void flip(i.id, !i.done)}>
      <span><Check aria-hidden /></span><em>{i.text}</em>
    </button>
  );

  return (
    <div className="os-app os-groceries">
      <header className="os-head">
        <h1>Groceries</h1>
        <button className="os-pill" onClick={(e) => { e.currentTarget.blur(); setTyping(true); }}><Plus aria-hidden /> Add</button>
      </header>
      {data && !open.length && !done.length && <p className="os-empty">Nothing on the list.</p>}
      <div className="os-aisles">
        {open.map((g) => <section key={g.aisle}><h2>{g.aisle}</h2>{g.items.map(row)}</section>)}
        {done.length > 0 && <section><h2>In the cart</h2>{done.map(row)}</section>}
      </div>
      {typing && (
        <LazyKeyboard title="Add to groceries" value={draft} onChange={setDraft} onSubmit={() => { void add(draft); setDraft(""); setTyping(false); }} onClose={() => setTyping(false)} submitLabel="Add" placeholder="milk, eggs and bread" />
      )}
    </div>
  );
}
