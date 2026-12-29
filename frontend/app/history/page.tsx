"use client";

import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Clock,
  Database,
  ExternalLink,
  History,
  Loader2,
  Plus,
  RotateCcw,
  Search,
  Trash2,
  XCircle,
} from "lucide-react";
import { useAuth } from "@/components/auth/AuthContext";
import { AppShell } from "@/components/dashboard/AppShell";
import { Badge, statusToVariant } from "@/components/ui/Badge";
import {
  ApiError,
  cancelResearch,
  deleteResearchSession,
  fetchResearchHistory,
  retryResearch,
} from "@/lib/api";
import type { ResearchJobStatus, ResearchSessionSummary } from "@/lib/types";
import { formatShortDateTime } from "@/lib/utils";

const PAGE_SIZE = 10;

const STATUS_OPTIONS: Array<{ label: string; value: ResearchJobStatus | "" }> = [
  { label: "All statuses", value: "" },
  { label: "Completed", value: "completed" },
  { label: "Running", value: "running" },
  { label: "Queued", value: "queued" },
  { label: "Failed", value: "failed" },
  { label: "Interrupted", value: "interrupted" },
  { label: "Cancelled", value: "cancelled" },
];

export default function HistoryPage() {
  const router = useRouter();
  const { accessToken, getAccessToken } = useAuth();
  const [searchInput, setSearchInput] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<ResearchJobStatus | "">("");
  const [offset, setOffset] = useState(0);

  const [items, setItems] = useState<ResearchSessionSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [sidebarRefresh, setSidebarRefresh] = useState(0);

  const loadHistory = useCallback(async () => {
    const token = accessToken || (await getAccessToken());
    if (!token) {
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const data = await fetchResearchHistory(token, {
        q: appliedQuery,
        status: statusFilter,
        limit: PAGE_SIZE,
        offset,
      });
      setItems(data.items);
      setTotal(data.total);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load research history."
      );
    } finally {
      setLoading(false);
    }
  }, [accessToken, getAccessToken, appliedQuery, statusFilter, offset]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setOffset(0);
    setAppliedQuery(searchInput.trim());
  };

  const handleCancel = async (researchId: string) => {
    const token = await getAccessToken();
    if (!token) return;

    setCancellingId(researchId);
    setError(null);
    try {
      await cancelResearch(token, researchId);
      setSidebarRefresh((prev) => prev + 1);
      await loadHistory();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Unable to cancel research session."
      );
    } finally {
      setCancellingId(null);
    }
  };

  const handleDelete = async (researchId: string) => {
    const token = await getAccessToken();
    if (!token) return;

    setDeletingId(researchId);
    setError(null);
    try {
      await deleteResearchSession(token, researchId);
      setSidebarRefresh((prev) => prev + 1);
      await loadHistory();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Unable to delete research session."
      );
    } finally {
      setDeletingId(null);
    }
  };

  const handleRetry = async (researchId: string) => {
    if (retryingId) return;
    const token = await getAccessToken();
    if (!token) return;

    setRetryingId(researchId);
    setError(null);
    try {
      await retryResearch(token, researchId);
      router.push(`/research/${researchId}`);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to retry generation for this session."
      );
      setRetryingId(null);
    }
  };

  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <AppShell
      breadcrumb="Research History"
      backHref="/"
      backLabel="Dashboard"
      refreshTrigger={sidebarRefresh}
    >
      <div className="w-full max-w-[1320px] space-y-7 min-w-0">
        <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-4">
          <div className="space-y-1.5 min-w-0">
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="text-[28px] sm:text-[34px] font-semibold tracking-[-0.03em] leading-tight text-slate-900">
                Research History
              </h1>
              {!loading && (
                <span className="inline-flex items-center rounded-full border border-slate-200 bg-white px-3 py-0.5 text-[13px] font-semibold text-slate-600 tabular-nums">
                  {total} {total === 1 ? "session" : "sessions"}
                </span>
              )}
            </div>
            <p className="text-[15px] text-slate-600">
              Browse, filter, reopen, retry, and manage all saved research sessions.
            </p>
          </div>
          <Link
            href="/"
            className="inline-flex w-full sm:w-auto items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-[14.5px] font-semibold text-white shadow-xs hover:bg-indigo-700 transition-colors shrink-0"
          >
            <Plus className="h-4.5 w-4.5" />
            New Research
          </Link>
        </div>

        {/* Search & Filter Controls */}
        <form
          onSubmit={handleSearchSubmit}
          className="rf-card flex flex-col sm:flex-row gap-3 rounded-2xl p-4"
        >
          <div className="relative flex-1 min-w-0">
            <Search className="h-4.5 w-4.5 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search by topic..."
              className="w-full rounded-xl border border-slate-300 bg-white pl-10 pr-3.5 py-2.5 text-[15px] text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => {
              setOffset(0);
              setStatusFilter(e.target.value as ResearchJobStatus | "");
            }}
            className="w-full sm:w-auto rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-[14.5px] text-slate-700 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
          >
            {STATUS_OPTIONS.map((opt) => (
              <option key={opt.label} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          <button
            type="submit"
            className="w-full sm:w-auto rounded-xl bg-slate-900 px-5 py-2.5 text-[14.5px] font-semibold text-white hover:bg-slate-800 transition-colors"
          >
            Search
          </button>
        </form>

        {error && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3.5 text-[14.5px] text-rose-800"
          >
            <AlertCircle className="h-4.5 w-4.5 shrink-0 mt-0.5 text-rose-600" />
            <span className="break-words">{error}</span>
          </div>
        )}

        {/* History List */}
        {loading ? (
          <div className="rf-card rounded-2xl p-12 flex items-center justify-center gap-2.5 text-[15px] text-slate-500">
            <Loader2 className="h-5 w-5 animate-spin text-indigo-600" />
            Loading research sessions...
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white/70 p-12 text-center space-y-3">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-slate-100 text-slate-500">
              <History className="h-5.5 w-5.5" />
            </div>
            <p className="text-[17px] font-semibold text-slate-800">
              No matching research sessions
            </p>
            <p className="text-[14px] text-slate-500 max-w-md mx-auto">
              {appliedQuery || statusFilter
                ? "Try clearing your search filter or start a new research run."
                : "Submit a topic on the dashboard to save your first research report."}
            </p>
          </div>
        ) : (
          <div className="rf-card rounded-2xl overflow-hidden">
            <div className="divide-y divide-slate-100">
              {items.map((item) => {
                const statusBadge = item.final_status || item.stage || item.status;
                const isDeleting = deletingId === item.research_id;
                const isCancelling = cancellingId === item.research_id;
                const isRetrying = retryingId === item.research_id;
                const isActive = item.status === "queued" || item.status === "running";

                return (
                  <div
                    key={item.research_id}
                    className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 p-5 hover:bg-slate-50/70 transition-colors"
                  >
                    <div className="space-y-2 min-w-0">
                      <Link
                        href={`/research/${item.research_id}`}
                        className="block text-[17px] font-semibold text-slate-900 hover:text-indigo-600 leading-snug line-clamp-2 break-words transition-colors"
                      >
                        {item.topic}
                      </Link>
                      <div className="flex flex-wrap items-center gap-2.5 text-[13px] text-slate-500">
                        <Badge
                          label={statusBadge}
                          variant={statusToVariant(statusBadge)}
                        />
                        {item.evidence_saved && item.recoverable && (
                          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[12.5px] font-semibold text-emerald-700 whitespace-nowrap shrink-0">
                            <Database className="h-3.5 w-3.5" />
                            Evidence Saved
                          </span>
                        )}
                        {(item.retry_count ?? 0) > 0 && (
                          <span className="font-medium text-indigo-700">
                            Retries: {item.retry_count}
                          </span>
                        )}
                        <span className="inline-flex items-center gap-1">
                          <Clock className="h-3.5 w-3.5 text-slate-400" />
                          {formatShortDateTime(item.created_at)}
                        </span>
                        <span>
                          Score:{" "}
                          <strong className="font-semibold text-slate-800">
                            {item.review_score !== null &&
                            item.review_score !== undefined
                              ? `${item.review_score}/10`
                              : "—"}
                          </strong>
                        </span>
                      </div>
                      {item.error_message && (
                        <p className="text-[13.5px] text-rose-700 line-clamp-2 break-words">
                          {item.error_message}
                        </p>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto shrink-0">
                      {item.recoverable && !isActive && (
                        <button
                          type="button"
                          onClick={() => void handleRetry(item.research_id)}
                          disabled={Boolean(retryingId)}
                          className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-[13.5px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                        >
                          {isRetrying ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : (
                            <RotateCcw className="h-4 w-4" />
                          )}
                          {isRetrying ? "Retrying..." : "Retry Generation"}
                        </button>
                      )}

                      <Link
                        href={`/research/${item.research_id}`}
                        className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-[13.5px] font-medium text-slate-700 hover:border-slate-300 hover:bg-slate-50 transition-colors"
                      >
                        <ExternalLink className="h-4 w-4" />
                        {isActive ? "View Progress" : "Open Report"}
                      </Link>

                      {isActive && (
                        <button
                          type="button"
                          onClick={() => void handleCancel(item.research_id)}
                          disabled={isCancelling || isDeleting}
                          className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-[13.5px] font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                        >
                          {isCancelling ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : (
                            <XCircle className="h-4 w-4" />
                          )}
                          {isCancelling ? "Cancelling..." : "Cancel"}
                        </button>
                      )}

                      <button
                        type="button"
                        onClick={() => void handleDelete(item.research_id)}
                        disabled={isDeleting || isActive}
                        title={
                          isActive
                            ? "Cancel an active research run before deleting"
                            : "Delete research session"
                        }
                        className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-[13.5px] font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                      >
                        {isDeleting ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <Trash2 className="h-4 w-4" />
                        )}
                        Delete
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Pagination */}
            {total > PAGE_SIZE && (
              <div className="flex flex-col sm:flex-row items-center justify-between gap-3 border-t border-slate-200/90 bg-slate-50/80 px-5 py-3.5 text-[13.5px] text-slate-600">
                <span>
                  Page <strong className="text-slate-900">{currentPage}</strong> of{" "}
                  <strong className="text-slate-900">{totalPages}</strong> ({total} total)
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={offset === 0}
                    onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13.5px] font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 transition-colors"
                  >
                    <ChevronLeft className="h-4 w-4" />
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={offset + PAGE_SIZE >= total}
                    onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-[13.5px] font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 transition-colors"
                  >
                    Next
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </AppShell>
  );
}
