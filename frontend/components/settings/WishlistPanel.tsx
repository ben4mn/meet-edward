"use client";

// Settings → Work → Improving myself (slug `wishlist`). Edward's own list of
// changes to himself: he builds and ships them, so nothing here waits for
// the owner. The owner asks for one, puts one first, or drops one — dropping is a
// status, so it can be undone and Edward knows it was the owner. Grouping, order
// and wording live in lib/wishlist.ts. ?id= (the Work room's timeline)
// unfolds that wish's section, scrolls to it and marks it.

import { setVisibleInterval } from "@/lib/visibleInterval";
import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { GitPullRequest, Lightbulb, MessageSquare, Plus } from "lucide-react";
import { createWish, getWishlist, updateWish } from "@/lib/api";
import { useBuildReloadHold } from "@/lib/buildReload";
import { clearUrlParams, readParam } from "@/lib/deepLink";
import { getMadeWidgets } from "@/lib/made";
import { describeWish, foldsDetail, groupWishes, type WishItem } from "@/lib/wishlist";
import {
  Button,
  Card,
  EmptyState,
  Field,
  Input,
  Notice,
  Pill,
  Row,
  SectionLabel,
  Sheet,
  Skeleton,
  cn,
  useToast,
} from "@/components/ui";

const POLL_MS = 30_000;

export interface WishlistPanelProps {
  isExpanded?: boolean;
  hideHeader?: boolean;
  /** Tests: the ?id= deep link without a router. */
  initialId?: string | null;
}

export function WishlistPanel(props: WishlistPanelProps) {
  return (
    <Suspense
      fallback={
        <Card>
          <Skeleton lines={3} />
        </Card>
      }
    >
      <WishlistBody {...props} />
    </Suspense>
  );
}

const wishDomId = (id: string) => `wish-${id}`;
/** How long a deep-linked wish stays marked. */
const HIGHLIGHT_MS = 4000;

function WishlistBody({ initialId }: WishlistPanelProps) {
  const params = useSearchParams();
  const deepId = initialId ?? readParam(params, "id");
  const [highlight, setHighlight] = useState<string | null>(null);
  const { toast } = useToast();
  const [items, setItems] = useState<WishItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [openSections, setOpenSections] = useState<Set<string>>(() => new Set());

  const load = useCallback(async () => {
    try {
      setItems(await getWishlist());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    load();
    return setVisibleInterval(load, POLL_MS);
  }, [load]);

  const patch = async (id: string, change: Partial<Pick<WishItem, "status" | "priority">>) => {
    setItems((prev) => prev?.map((i) => (i.id === id ? { ...i, ...change } : i)) ?? prev);
    try {
      await updateWish(id, change);
    } catch (e) {
      toast({ title: "I couldn't change that one.", body: e instanceof Error ? e.message : undefined, tone: "bad" });
    } finally {
      load();
    }
  };

  const drop = (item: WishItem) => {
    patch(item.id, { status: "declined" });
    toast({
      title: "Dropped",
      body: item.title,
      undo: () => patch(item.id, { status: "open" }),
    });
  };

  // ?id= once: unfold its section, mark it, scroll to it.
  const openedDeep = useRef<string | null>(null);
  useEffect(() => {
    if (!deepId || !items || openedDeep.current === deepId) return;
    openedDeep.current = deepId;
    clearUrlParams(["id"]);
    const section = groupWishes(items).find((sec) => sec.items.some((i) => i.id === deepId));
    if (!section) {
      toast({ title: "That one isn't on my list any more.", tone: "neutral" });
      return;
    }
    if (section.folded) setOpenSections((o) => new Set(o).add(section.id));
    setHighlight(deepId);
  }, [deepId, items, toast]);

  // Scroll once the marked wish is on the page (its section may have just
  // unfolded), then let the mark fade.
  const scrolledTo = useRef<string | null>(null);
  useEffect(() => {
    if (!highlight || scrolledTo.current === highlight) return;
    const el = document.getElementById(wishDomId(highlight));
    if (el) {
      scrolledTo.current = highlight;
      el.scrollIntoView?.({ block: "center", behavior: "smooth" });
    }
  });

  useEffect(() => {
    if (!highlight) return;
    const t = setTimeout(() => setHighlight(null), HIGHLIGHT_MS);
    return () => clearTimeout(t);
  }, [highlight]);

  const sections = groupWishes(items ?? []);

  return (
    <div className="space-y-6">
      <AddWish onAdded={load} />

      {failed && !items ? (
        <Notice
          tone="bad"
          title="I can't read my list right now."
          action={
            <Button variant="ghost" size="sm" onClick={load}>
              Try again
            </Button>
          }
        />
      ) : items === null ? (
        <div className="space-y-2">
          <Card>
            <Skeleton lines={3} />
          </Card>
          <Card>
            <Skeleton lines={2} />
          </Card>
        </div>
      ) : sections.length === 0 ? (
        <Card>
          <EmptyState icon={<Lightbulb />}>Nothing to change right now. What I want to do better lands here, and I build it myself.</EmptyState>
        </Card>
      ) : (
        sections.map((s) => {
          const folded = s.folded && !openSections.has(s.id);
          return (
            <section key={s.id} className="space-y-2">
              {s.folded ? (
                <Card className="px-3 py-0">
                  <Row
                    title={s.label}
                    trailing={s.items.length}
                    expanded={!folded}
                    onClick={() =>
                      setOpenSections((o) => {
                        const next = new Set(o);
                        if (next.has(s.id)) next.delete(s.id);
                        else next.add(s.id);
                        return next;
                      })
                    }
                  />
                </Card>
              ) : (
                <SectionLabel action={s.items.length}>{s.label}</SectionLabel>
              )}
              {folded
                ? null
                : s.items.map((i) => (
                    <div
                      key={i.id}
                      id={wishDomId(i.id)}
                      data-wish-id={i.id}
                      data-highlight={highlight === i.id ? "true" : undefined}
                      className={cn(
                        "scroll-mt-4 rounded-lg transition-shadow duration-slow",
                        highlight === i.id && "ring-2 ring-terminal/50 ring-offset-2 ring-offset-primary-bg",
                      )}
                    >
                      <WishCard item={i} onPatch={patch} onDrop={() => drop(i)} />
                    </div>
                  ))}
            </section>
          );
        })
      )}
      <MadeLink />
    </div>
  );
}

/** The way to the small pages he made (/made); nothing while there are none. */
function MadeLink() {
  const [count, setCount] = useState(0);
  useEffect(() => {
    let alive = true;
    getMadeWidgets()
      .then((w) => alive && setCount(w.length))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);
  if (!count) return null;
  return (
    <Card className="px-3 py-0">
      <Row title="Pages I've made" trailing={count} href="/made" />
    </Card>
  );
}

function WishCard({
  item,
  onPatch,
  onDrop,
}: {
  item: WishItem;
  onPatch: (id: string, change: Partial<Pick<WishItem, "status" | "priority">>) => void;
  onDrop: () => void;
}) {
  const [showDetail, setShowDetail] = useState(false);
  const closed = item.status === "done" || item.status === "declined";
  const next = item.status === "open" || item.status === "planned";
  const folds = foldsDetail(item.detail);
  return (
    <Card as="article" className={cn("space-y-3 p-4", closed && "opacity-80")}>
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-callout text-text-primary [overflow-wrap:anywhere]">{item.title}</span>
          {next && item.priority === 1 ? <Pill tone="info">first</Pill> : null}
        </div>
        <p className="text-footnote text-text-secondary [overflow-wrap:anywhere]">{item.why}</p>
        {item.detail ? (
          folds && !showDetail ? (
            <button
              type="button"
              onClick={() => setShowDetail(true)}
              className="-mx-1 inline-flex min-h-[36px] items-center rounded-sm px-1 text-footnote font-medium text-text-secondary hover:text-text-primary"
            >
              Show the detail
            </button>
          ) : (
            <p className="whitespace-pre-wrap text-footnote text-text-secondary [overflow-wrap:anywhere]">{item.detail}</p>
          )
        ) : null}
        <div className="flex flex-wrap items-center gap-x-2 text-caption text-text-muted">
          <span>{describeWish(item)}</span>
          {item.conversation_id ? (
            <Link
              href={`/chat?c=${encodeURIComponent(item.conversation_id)}`}
              className="inline-flex min-h-[32px] items-center gap-1 font-medium text-text-secondary hover:text-text-primary"
            >
              <MessageSquare className="h-3 w-3" /> open the chat
            </Link>
          ) : null}
          {item.pr_url ? (
            <a
              href={item.pr_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex min-h-[32px] items-center gap-1 font-medium text-text-secondary hover:text-text-primary"
            >
              <GitPullRequest className="h-3 w-3" /> see the change
            </a>
          ) : null}
        </div>
      </div>

      {next ? (
        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            size="sm"
            className="-ml-3"
            onClick={() => onPatch(item.id, { priority: item.priority === 1 ? 2 : 1 })}
            aria-label={`${item.priority === 1 ? "No rush" : "Do this first"}: ${item.title}`}
          >
            {item.priority === 1 ? "No rush" : "Do this first"}
          </Button>
          <Button variant="ghost" size="sm" className="-mr-3 ml-auto hover:text-bad" onClick={onDrop} aria-label={`Drop ${item.title}`}>
            Drop it
          </Button>
        </div>
      ) : item.status === "declined" ? (
        <Button
          variant="ghost"
          size="sm"
          className="-ml-3"
          onClick={() => onPatch(item.id, { status: "open" })}
          aria-label={`Bring back ${item.title}`}
        >
          Bring it back
        </Button>
      ) : null}
    </Card>
  );
}

function AddWish({ onAdded }: { onAdded: () => void }) {
  const { toast } = useToast();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const ready = title.trim().length > 0 && why.trim().length > 0;
  // A deploy's reload waits while a wish is half written in the open sheet
  // (lib/buildReload.ts): its fields are one-line inputs, which count only while
  // focused, and the phone drops focus in the background.
  useBuildReloadHold(open && (title.trim() !== "" || why.trim() !== ""));

  const submit = async () => {
    if (!ready || busy) return;
    setBusy(true);
    try {
      await createWish({ title: title.trim(), why: why.trim() });
      setTitle("");
      setWhy("");
      setOpen(false);
      toast({ title: "On my list", tone: "ok" });
      onAdded();
    } catch (e) {
      toast({ title: "I couldn't add that.", body: e instanceof Error ? e.message : undefined, tone: "bad" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Button variant="secondary" size="sm" icon={<Plus />} onClick={() => setOpen(true)}>
        Ask for a change
      </Button>
      <Sheet
        open={open}
        onClose={() => setOpen(false)}
        title="Ask for a change"
        description="What should I do better? I pick it up in my own time, build it, test it and tell you when it's live."
        footer={
          <Button variant="primary" className="w-full" onClick={submit} disabled={!ready} loading={busy} aria-label="Add it">
            Add
          </Button>
        }
      >
        <div className="space-y-4">
          <Field label="What should I be able to do?">
            <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Watch the garage camera" />
          </Field>
          <Field label="Why it matters">
            <Input
              value={why}
              onChange={(e) => setWhy(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") submit();
              }}
              placeholder="So I can tell you when a package lands"
            />
          </Field>
        </div>
      </Sheet>
    </>
  );
}
