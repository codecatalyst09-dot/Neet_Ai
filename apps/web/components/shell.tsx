"use client";

import {
  BarChart3, BookOpen, Bot, ChartColumnStacked, CircleAlert, ClipboardList, FileStack, FileText, Gauge, Home, Library, ListChecks, LogOut, Menu, MessageSquareText, NotebookPen, ScrollText, Settings, Users, X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { useSWRConfig } from "swr";
import type { NotebookSummary } from "@neet/shared-types";
import { Brand } from "@/components/brand";
import { useSession } from "@/components/session";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, useApi } from "@/lib/api";
import { ease, seconds, springs } from "@/lib/motion";
import { cn } from "@/lib/utils";

const STUDENT = [
  { href: "/dashboard", label: "Dashboard", icon: Home },
  { href: "/tests", label: "Tests", icon: ClipboardList },
  { href: "/notebook", label: "Mistake notebook", icon: NotebookPen },
  { href: "/papers", label: "Previous papers", icon: FileStack },
  { href: "/bank", label: "Question bank", icon: Library },
  { href: "/progress", label: "Progress", icon: BarChart3 },
  { href: "/pattern", label: "Paper pattern", icon: ChartColumnStacked },
  { href: "/syllabus", label: "Syllabus", icon: BookOpen },
];
const ADMIN = [
  { href: "/admin", label: "Overview", icon: Gauge },
  { href: "/admin/documents", label: "Documents", icon: FileText },
  { href: "/admin/questions", label: "Questions", icon: ListChecks },
  { href: "/admin/reports", label: "Reported mistakes", icon: CircleAlert },
  { href: "/admin/feedback", label: "Student feedback", icon: MessageSquareText },
  { href: "/admin/syllabus", label: "Syllabus versions", icon: BookOpen },
  { href: "/admin/ai", label: "AI model", icon: Bot },
  { href: "/admin/users", label: "Users", icon: Users },
  { href: "/admin/audit", label: "Audit log", icon: ScrollText },
];

export function Shell({ children }: { children: ReactNode }) {
  const { user } = useSession();
  const path = usePathname();
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const [open, setOpen] = useState(false);
  const { data: notebook } = useApi<NotebookSummary>("/notebook/summary");

  const item = ({ href, label, icon: Icon }: (typeof STUDENT)[number], where: string) => {
    const active = path === href || (href !== "/admin" && path.startsWith(`${href}/`));
    return (
      <Link key={href} href={href} aria-current={active ? "page" : undefined} onClick={() => setOpen(false)}
        className={cn("relative isolate flex h-11 items-center gap-3 rounded-full px-4 text-[15px] text-muted transition-colors duration-200 hover:text-ink", active && "font-medium text-on-accent hover:text-on-accent")}>
        {active && <motion.span layoutId={`active-${where}`} transition={springs.snappy} className="absolute inset-0 -z-10 rounded-full bg-accent shadow-gloss" />}
        <Icon className="size-[18px] shrink-0" aria-hidden /> {label}
        {href === "/notebook" && !!notebook?.due && <span className={cn("ml-auto rounded-full px-2 py-0.5 text-xs font-medium tabular-nums", active ? "bg-white/20" : "bg-accent-soft text-accent")}>{notebook.due}<span className="sr-only"> ready</span></span>}
      </Link>
    );
  };

  async function signOut() {
    try {
      await api("/auth/logout", { method: "POST" });
      router.push("/login");
      await mutate(() => true, undefined, { revalidate: false }); // nothing of this account stays in memory
    } catch (e) {
      toast.fail(messageOf(e));
    }
  }

  const menu = (where: string) => (
    <>
      <nav aria-label="Main" className="space-y-1">{STUDENT.map((x) => item(x, where))}</nav>
      {user.role === "admin" && (
        <nav aria-label="Administration" className="mt-6 space-y-1">
          <p aria-hidden className="px-4 pb-1 text-sm text-muted">Administration</p>
          {ADMIN.map((x) => item(x, where))}
        </nav>
      )}
      <div className="mt-6 lg:mt-auto lg:pt-4">
        {item({ href: "/settings", label: "Settings", icon: Settings }, where)}
        <div className="mt-3 flex items-center gap-1 border-t pt-3">
          <span className="min-w-0 flex-1 truncate pl-4 text-sm text-muted" title={user.email}>{user.full_name || user.email}</span>
          <ThemeToggle />
          <Button variant="ghost" size="icon" onClick={signOut} aria-label="Sign out"><LogOut /></Button>
        </div>
      </div>
    </>
  );

  return (
    <div className="lg:grid lg:min-h-dvh lg:grid-cols-[17rem_minmax(0,1fr)]">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-full focus:bg-surface focus:px-5 focus:py-2.5">Skip to content</a>
      <div className="sticky top-0 z-30 px-3 pt-3 lg:hidden">
        <div className="rounded-[28px] bg-surface/85 shadow-lift backdrop-blur-xl">
          <div className="flex h-14 items-center justify-between pr-2 pl-5">
            <Brand href="/dashboard" />
            <Button variant="ghost" size="icon" aria-expanded={open} aria-controls="nav" aria-label={open ? "Close menu" : "Open menu"} onClick={() => setOpen(!open)}>
              {open ? <X /> : <Menu />}
            </Button>
          </div>
          <AnimatePresence initial={false}>
            {open && (
              <motion.div id="nav" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: seconds.fast, ease: ease.smooth }}
                className="max-h-[calc(100dvh-6rem)] overflow-y-auto p-3 pt-1">{menu("phone")}</motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
      <aside className="sticky top-0 hidden h-dvh p-3 pr-0 lg:block">
        <div className="flex h-full flex-col overflow-y-auto rounded-xl bg-surface p-3 shadow-lift">
          <div className="px-4 pt-3 pb-6"><Brand href="/dashboard" /></div>
          {menu("side")}
        </div>
      </aside>
      <main id="main" className="mx-auto w-full max-w-6xl px-4 py-8 sm:px-8 lg:py-12">{children}</main>
    </div>
  );
}
