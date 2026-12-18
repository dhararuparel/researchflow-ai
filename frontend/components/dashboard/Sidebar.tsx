"use client";

import React from "react";
import {
  Clock,
  FlaskConical,
  LayoutDashboard,
  Plus,
  X,
} from "lucide-react";
import type { HealthResponse, SessionHistoryItem } from "@/lib/types";
import { formatShortDateTime } from "@/lib/utils";
import { Badge, statusToVariant } from "@/components/ui/Badge";

interface SidebarProps {
  activeView: "dashboard" | "workspace";
  activeResearchId: string | null;
  history: SessionHistoryItem[];
  health: HealthResponse | null;
  healthError: string | null;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onSelectDashboard: () => void;
  onNewResearch: () => void;
  onSelectSession: (researchId: string) => void;
  onClearHistory: () => void;
}

export function Sidebar({
  activeView,
  activeResearchId,
  history,
  health,
  healthError,
  mobileOpen,
  onCloseMobile,
  onSelectDashboard,
  onNewResearch,
  onSelectSession,
  onClearHistory,
}: SidebarProps) {
  const sidebarContent = (
    <div className="flex h-full flex-col bg-white border-r border-slate-200 w-72">
      {/* Brand */}
      <div className="flex items-center justify-between px-5 py-4 border-b border-slate-200">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white shadow-xs">
            <FlaskConical className="h-4 w-4" />
          </div>
          <div>
            <div className="text-sm font-semibold text-slate-900 leading-tight">
              ResearchFlow AI
            </div>
            <div className="text-[11px] text-slate-500">
              Three-Agent Platform
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close navigation"
          className="rounded-md p-1 text-slate-500 hover:bg-slate-100 lg:hidden"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Primary navigation */}
      <div className="p-3 space-y-1">
        <button
          type="button"
          onClick={() => {
            onSelectDashboard();
            onCloseMobile();
          }}
          className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
            activeView === "dashboard"
              ? "bg-slate-100 text-slate-900"
              : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
          }`}
        >
          <LayoutDashboard className="h-4 w-4 text-slate-500" />
          Dashboard
        </button>

        <button
          type="button"
          onClick={() => {
            onNewResearch();
            onCloseMobile();
          }}
          className="flex w-full items-center gap-2.5 rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white shadow-xs hover:bg-blue-700 transition-colors"
        >
          <Plus className="h-4 w-4" />
          New Research
        </button>
      </div>

      {/* Session history */}
      <div className="flex-1 overflow-y-auto px-3 pt-3 pb-4 border-t border-slate-100">
        <div className="flex items-center justify-between px-2 mb-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Session History
          </span>
          {history.length > 0 && (
            <button
              type="button"
              onClick={onClearHistory}
              className="text-[11px] text-slate-500 hover:text-slate-800"
            >
              Clear
            </button>
          )}
        </div>

        {history.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-200 px-3 py-4 text-xs text-slate-500 text-center">
            No research runs in this browser session yet.
          </div>
        ) : (
          <ul className="space-y-1.5">
            {history.map((item) => {
              const isSelected =
                activeView === "workspace" &&
                activeResearchId === item.research_id;
              const badgeLabel = item.final_status || item.status;
              return (
                <li key={item.research_id}>
                  <button
                    type="button"
                    onClick={() => {
                      onSelectSession(item.research_id);
                      onCloseMobile();
                    }}
                    className={`w-full rounded-lg border p-2.5 text-left transition-colors ${
                      isSelected
                        ? "border-blue-300 bg-blue-50/60"
                        : "border-slate-200/80 bg-white hover:border-slate-300 hover:bg-slate-50"
                    }`}
                  >
                    <div className="text-xs font-medium text-slate-900 line-clamp-2 mb-1.5">
                      {item.topic}
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <Badge
                        label={badgeLabel}
                        variant={statusToVariant(badgeLabel)}
                      />
                      <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                        <Clock className="h-3 w-3" />
                        {item.latest_score !== null &&
                        item.latest_score !== undefined
                          ? `${item.latest_score}/10`
                          : formatShortDateTime(item.created_at)}
                      </span>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        <p className="mt-3 px-2 text-[11px] leading-relaxed text-slate-400">
          Session history is temporary in this browser tab/session and is not
          persisted to a database.
        </p>
      </div>

      {/* Backend status footer */}
      <div className="border-t border-slate-200 p-3.5 bg-slate-50/70">
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-slate-700">API Status</span>
          {health ? (
            <span className="inline-flex items-center gap-1.5 text-emerald-700 font-medium">
              <span className="h-2 w-2 rounded-full bg-emerald-500" />
              Connected
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 text-rose-700 font-medium">
              <span className="h-2 w-2 rounded-full bg-rose-500" />
              Offline
            </span>
          )}
        </div>
        {health ? (
          <div className="mt-1.5 text-[11px] text-slate-500 space-y-0.5">
            <div>
              Model: <span className="font-mono text-slate-700">{health.model}</span>
            </div>
            <div>
              Keys configured:{" "}
              <span
                className={
                  health.config_ready ? "text-emerald-700 font-medium" : "text-rose-700 font-medium"
                }
              >
                {health.config_ready ? "Ready" : "Missing keys"}
              </span>
            </div>
          </div>
        ) : (
          <p className="mt-1 text-[11px] text-rose-600 line-clamp-2">
            {healthError || "Start FastAPI backend on port 8000."}
          </p>
        )}
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden lg:block shrink-0">{sidebarContent}</aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/30 backdrop-blur-[1px]"
            onClick={onCloseMobile}
          />
          <div className="relative z-10 h-full">{sidebarContent}</div>
        </div>
      )}
    </>
  );
}
