"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { EdwardAvatar } from "../EdwardAvatar";
import {
  BookOpen,
  Rocket,
  Settings,
  Puzzle,
  Layers,
  Brain,
  Sparkles,
  MessageSquare,
  Terminal,
  MonitorSmartphone,
  LayoutDashboard,
  Shield,
  Wrench,
  CircleArrowUp,
  GraduationCap,
  WandSparkles,
  Monitor,
  ArrowLeft,
  Menu,
  X,
} from "lucide-react";
import { DOCS_PAGES, DOCS_SECTIONS } from "../../lib/docsNav";

type Icon = React.ComponentType<{ className?: string }>;

const ICONS: Record<string, Icon> = {
  introduction: BookOpen,
  "beginner-guide": GraduationCap,
  "setup-with-ai": WandSparkles,
  "getting-started": Rocket,
  configuration: Settings,
  "platform-support": Monitor,
  upgrading: CircleArrowUp,
  app: LayoutDashboard,
  memory: Brain,
  mind: Sparkles,
  listening: MessageSquare,
  computer: Terminal,
  surfaces: MonitorSmartphone,
  "guard-rails": Shield,
  skills: Puzzle,
  adapting: Wrench,
  architecture: Layers,
};

type NavItem =
  | { type: "section"; label: string }
  | { type: "link"; href: string; label: string; icon: Icon };

const NAV_ITEMS: NavItem[] = DOCS_SECTIONS.flatMap((section): NavItem[] => [
  { type: "section", label: section },
  ...DOCS_PAGES.filter((page) => page.section === section).map(
    (page): NavItem => ({
      type: "link",
      href: `/docs/${page.slug}`,
      label: page.label,
      icon: ICONS[page.slug] ?? BookOpen,
    })
  ),
]);

export function DocsSidebar() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);

  const nav = (
    <nav className="flex flex-col gap-1">
      {NAV_ITEMS.map((item, i) => {
        if (item.type === "section") {
          return (
            <div
              key={item.label}
              className={`px-3 pt-4 pb-1 text-[13px] font-medium text-[#56707e] ${i === 0 ? "pt-0" : ""}`}
            >
              {item.label}
            </div>
          );
        }
        const { href, label, icon: Icon } = item;
        const active = pathname === href;
        return (
          <Link
            key={href}
            href={href}
            onClick={() => setOpen(false)}
            className={`flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
              active
                ? "bg-[#dcecf5] text-[#0f2a3a]"
                : "text-[#43606f] hover:text-[#0f2a3a] hover:bg-[#e3eff6]"
            }`}
          >
            <Icon className="w-4 h-4 shrink-0" />
            {label}
          </Link>
        );
      })}
    </nav>
  );

  return (
    <>
      {/* Mobile toggle */}
      <button
        onClick={() => setOpen(!open)}
        className="lg:hidden fixed top-4 left-4 z-50 p-2 rounded-lg bg-[#e3eff6] border border-[#0f2a3a]/15 text-[#0f2a3a]"
        aria-label="Toggle sidebar"
      >
        {open ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
      </button>

      {/* Mobile overlay */}
      {open && (
        <div
          className="lg:hidden fixed inset-0 z-40 bg-black/50"
          onClick={() => setOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed top-0 left-0 z-40 h-screen w-64 bg-[#f5fafd] border-r border-[#0f2a3a]/10 flex flex-col p-5 transition-transform duration-200 lg:translate-x-0 lg:sticky lg:z-auto overflow-y-auto ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center gap-2.5 mb-6">
          <EdwardAvatar size={28} />
          <span className="font-semibold tracking-[-0.03em] text-[#0f2a3a] text-sm tracking-tight">
            Edward Docs
          </span>
        </div>

        <Link
          href="/"
          className="flex items-center gap-2 text-xs text-[#43606f] hover:text-[#0f2a3a] transition-colors mb-6"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back to home
        </Link>

        {nav}
      </aside>
    </>
  );
}
