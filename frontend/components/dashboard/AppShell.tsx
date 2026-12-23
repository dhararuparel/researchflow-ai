"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Loader2, Menu } from "lucide-react";
import { useAuth } from "@/components/auth/AuthContext";
import { Sidebar } from "@/components/dashboard/Sidebar";
import { fetchHealth, fetchResearchHistory } from "@/lib/api";
import type { HealthResponse, ResearchSessionSummary } from "@/lib/types";

interface AppShellProps {
  breadcrumb: string;
  backHref?: string;
  backLabel?: string;
  children: React.ReactNode;
  refreshTrigger?: number;
}

export function AppShell({
  breadcrumb,
  backHref,
  backLabel,
  children,
  refreshTrigger = 0,
}: AppShellProps) {
  const router = useRouter();
  const { user, profile, accessToken, loading, signOut } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [recentSessions, setRecentSessions] = useState<ResearchSessionSummary[]>([]);

  const loadSidebarData = useCallback(async () => {
    try {
      const h = await fetchHealth();
      setHealth(h);
      setHealthError(null);
    } catch (err) {
      setHealth(null);
      setHealthError(err instanceof Error ? err.message : "Backend API offline.");
    }

    if (!accessToken) return;
    try {
      const history = await fetchResearchHistory(accessToken, { limit: 6, offset: 0 });
      setRecentSessions(history.items);
    } catch {
      // Non-fatal in sidebar; page components show explicit errors.
    }
  }, [accessToken]);

  useEffect(() => {
    if (!loading && !user) {
      router.replace("/login");
    }
  }, [loading, user, router]);

  useEffect(() => {
    if (!loading && user) {
      void loadSidebarData();
    }
  }, [loading, user, refreshTrigger, loadSidebarData]);

  if (loading || !user) {
    return (
      <div className="min-h-dvh flex items-center justify-center bg-[#f6f7fb] text-slate-600 text-[15px] gap-2.5">
        <Loader2 className="h-5 w-5 animate-spin text-indigo-600" />
        Verifying session...
      </div>
    );
  }

  const displayName =
    profile?.display_name ||
    (typeof user.user_metadata?.display_name === "string"
      ? user.user_metadata.display_name
      : null) ||
    user.email?.split("@")[0] ||
    "Researcher";

  return (
    <div className="min-h-dvh flex rf-canvas text-slate-900">
      <Sidebar
        recentSessions={recentSessions}
        health={health}
        healthError={healthError}
        userEmail={user.email ?? null}
        displayName={displayName}
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
        onSignOut={signOut}
      />

      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 flex items-center justify-between gap-3 border-b border-slate-200/80 bg-white/90 backdrop-blur-md px-4 sm:px-8 h-16">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
              className="shrink-0 rounded-lg border border-slate-200 bg-white p-2 text-slate-600 hover:bg-slate-50 hover:text-slate-900 transition-colors lg:hidden"
            >
              <Menu className="h-4.5 w-4.5" />
            </button>
            {backHref ? (
              <Link
                href={backHref}
                className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-indigo-600 transition-colors truncate"
              >
                <ArrowLeft className="h-4 w-4 shrink-0" />
                <span className="truncate">{backLabel || "Back"}</span>
              </Link>
            ) : (
              <span className="text-[15px] font-semibold text-slate-900 truncate">
                {breadcrumb}
              </span>
            )}
          </div>

          <div className="hidden sm:flex items-center gap-2 rounded-full border border-slate-200/80 bg-white/80 px-3 py-1 text-[13px] font-medium text-slate-600 shrink-0">
            <span className="h-1.5 w-1.5 rounded-full bg-indigo-500" />
            ResearchFlow AI
          </div>
        </header>

        <main className="flex-1 px-4 sm:px-6 lg:px-8 xl:px-10 py-6 sm:py-8 min-w-0 overflow-x-hidden">
          {children}
        </main>
      </div>
    </div>
  );
}
