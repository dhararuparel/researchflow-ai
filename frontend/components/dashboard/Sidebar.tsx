"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Clock,
  FlaskConical,
  History,
  LayoutDashboard,
  LogOut,
  Plus,
  User as UserIcon,
  X,
} from "lucide-react";
import type { HealthResponse, ResearchSessionSummary } from "@/lib/types";
import { formatShortDateTime } from "@/lib/utils";
import { Badge, statusToVariant } from "@/components/ui/Badge";

interface SidebarProps {
  recentSessions: ResearchSessionSummary[];
  health: HealthResponse | null;
  healthError: string | null;
  userEmail: string | null;
  displayName: string | null;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onSignOut: () => Promise<void>;
}

export function Sidebar({
  recentSessions,
  health,
  healthError,
  userEmail,
  displayName,
  mobileOpen,
  onCloseMobile,
  onSignOut,
}: SidebarProps) {
  const pathname = usePathname();

  const navLinkClass = (active: boolean) =>
    `flex w-full items-center gap-3 rounded-lg px-3.5 py-2.5 text-[14px] font-medium transition-colors ${
      active
        ? "bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-200/70"
        : "text-slate-600 hover:bg-slate-100/80 hover:text-slate-900"
    }`;

  const iconClass = (active: boolean) =>
    `h-4.5 w-4.5 shrink-0 ${active ? "text-indigo-600" : "text-slate-400"}`;

  const initials = (displayName || userEmail || "R")
    .trim()
    .slice(0, 1)
    .toUpperCase();

  const sidebarContent = (
    <div className="flex h-full max-h-[100dvh] flex-col bg-white border-r border-slate-200/90 w-[min(19rem,85vw)] lg:w-[272px]">
      {/* Brand */}
      <div className="flex items-center justify-between px-5 h-16 border-b border-slate-200/80 shrink-0">
        <Link
          href="/"
          onClick={onCloseMobile}
          className="flex items-center gap-3 group"
        >
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-900 text-white shadow-xs group-hover:bg-indigo-600 transition-colors">
            <FlaskConical className="h-4.5 w-4.5" />
          </div>
          <div>
            <div className="text-[15px] font-semibold text-slate-900 leading-tight tracking-tight">
              ResearchFlow AI
            </div>
            <div className="text-[13px] text-slate-500 leading-tight mt-0.5">
              Multi-Agent Workspace
            </div>
          </div>
        </Link>
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close navigation"
          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 lg:hidden"
        >
          <X className="h-4.5 w-4.5" />
        </button>
      </div>

      {/* Primary Navigation */}
      <nav className="p-3.5 space-y-1.5">
        <Link
          href="/#new-research"
          onClick={onCloseMobile}
          className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-3.5 py-2.5 text-[14px] font-semibold text-white shadow-xs hover:bg-indigo-700 transition-colors mb-3"
        >
          <Plus className="h-4.5 w-4.5" />
          New Research
        </Link>

        <Link
          href="/"
          onClick={onCloseMobile}
          className={navLinkClass(pathname === "/")}
        >
          <LayoutDashboard className={iconClass(pathname === "/")} />
          Dashboard
        </Link>

        <Link
          href="/history"
          onClick={onCloseMobile}
          className={navLinkClass(pathname === "/history")}
        >
          <History className={iconClass(pathname === "/history")} />
          Research History
        </Link>

        <Link
          href="/profile"
          onClick={onCloseMobile}
          className={navLinkClass(pathname === "/profile")}
        >
          <UserIcon className={iconClass(pathname === "/profile")} />
          Profile
        </Link>
      </nav>

      {/* Recent Persistent Sessions */}
      <div className="flex-1 overflow-y-auto px-3.5 pt-4 pb-4 border-t border-slate-100">
        <div className="flex items-center justify-between px-1.5 mb-2.5">
          <span className="text-[12.5px] font-semibold uppercase tracking-wider text-slate-500">
            Recent Sessions
          </span>
          <Link
            href="/history"
            onClick={onCloseMobile}
            className="text-[13px] font-medium text-indigo-600 hover:text-indigo-700 hover:underline"
          >
            View all
          </Link>
        </div>

        {recentSessions.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/70 px-3.5 py-5 text-[13px] text-slate-500 text-center">
            No saved sessions yet.
          </div>
        ) : (
          <ul className="space-y-2">
            {recentSessions.map((item) => {
              const isSelected = pathname === `/research/${item.research_id}`;
              const badgeLabel = item.final_status || item.status;
              return (
                <li key={item.research_id}>
                  <Link
                    href={`/research/${item.research_id}`}
                    onClick={onCloseMobile}
                    className={`block w-full rounded-xl border p-3 text-left transition-all ${
                      isSelected
                        ? "border-indigo-300 bg-indigo-50/60 shadow-xs"
                        : "border-slate-200/80 bg-white hover:border-slate-300 hover:bg-slate-50/80"
                    }`}
                  >
                    <div className="text-[13.5px] font-medium text-slate-900 leading-snug line-clamp-2 mb-2 break-words">
                      {item.topic}
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Badge
                        label={badgeLabel}
                        variant={statusToVariant(badgeLabel)}
                      />
                      <span className="inline-flex items-center gap-1 text-[12.5px] text-slate-500 shrink-0">
                        <Clock className="h-3.5 w-3.5" />
                        {item.review_score !== null &&
                        item.review_score !== undefined
                          ? `${item.review_score}/10`
                          : formatShortDateTime(item.created_at)}
                      </span>
                    </div>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {/* User Profile + Logout + API Status */}
      <div className="border-t border-slate-200/90 p-4 bg-slate-50/80 space-y-3 shrink-0">
        <div className="flex items-center justify-between gap-2.5">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-indigo-100 text-indigo-700 text-sm font-semibold">
              {initials}
            </div>
            <div className="min-w-0">
              <div className="text-[14px] font-semibold text-slate-900 truncate">
                {displayName || "Authenticated User"}
              </div>
              <div className="text-[13px] text-slate-500 truncate">
                {userEmail || ""}
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void onSignOut()}
            title="Sign out"
            aria-label="Sign out"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13px] font-medium text-slate-700 hover:bg-slate-100 hover:text-slate-900 transition-colors shrink-0"
          >
            <LogOut className="h-3.5 w-3.5" />
            Logout
          </button>
        </div>

        <div className="border-t border-slate-200/80 pt-3">
          <div className="flex items-center justify-between text-[13px]">
            <span className="font-medium text-slate-600">API Status</span>
            {health ? (
              <span className="inline-flex items-center gap-1.5 text-emerald-700 font-semibold">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                Connected
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-rose-700 font-semibold">
                <span className="h-2 w-2 rounded-full bg-rose-500" />
                Offline
              </span>
            )}
          </div>
          {health ? (
            <div className="mt-1.5 text-[13px] text-slate-500 space-y-1">
              <div className="flex items-center justify-between gap-2">
                <span>Model</span>
                <span className="font-mono text-[12.5px] text-slate-700 truncate">
                  {health.model}
                </span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span>Database</span>
                <span className="text-slate-700 truncate">
                  {health.supabase_configured ? "Supabase PostgreSQL" : "In-Memory"}
                </span>
              </div>
            </div>
          ) : (
            <p className="mt-1 text-[13px] text-rose-600 line-clamp-2">
              {healthError || "Start FastAPI backend on port 8000."}
            </p>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden lg:block sticky top-0 h-dvh shrink-0 self-start z-20">
        {sidebarContent}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/35 backdrop-blur-[2px]"
            onClick={onCloseMobile}
          />
          <div className="relative z-10 h-[100dvh] max-w-[85vw]">{sidebarContent}</div>
        </div>
      )}
    </>
  );
}
