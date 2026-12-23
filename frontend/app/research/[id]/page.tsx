"use client";

import React, { use, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, Loader2, Trash2 } from "lucide-react";
import { useAuth } from "@/components/auth/AuthContext";
import { AppShell } from "@/components/dashboard/AppShell";
import { AgentPipeline } from "@/components/agents/AgentPipeline";
import { ReportViewer } from "@/components/report/ReportViewer";
import {
  ApiError,
  cancelResearch,
  connectResearchStream,
  deleteResearchSession,
  fetchResearchResult,
  fetchResearchStatus,
  retryResearch,
} from "@/lib/api";
import type {
  ResearchEvent,
  ResearchResultResponse,
  ResearchStatusResponse,
} from "@/lib/types";

export default function ResearchSessionPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id: researchId } = use(params);
  const router = useRouter();
  const { accessToken, getAccessToken, loading: authLoading } = useAuth();

  const [statusData, setStatusData] = useState<ResearchStatusResponse | null>(
    null
  );
  const [resultData, setResultData] = useState<ResearchResultResponse | null>(
    null
  );
  const [events, setEvents] = useState<ResearchEvent[]>([]);
  const [latestFeedback, setLatestFeedback] = useState<string | null>(null);
  const [streamState, setStreamState] = useState<
    "connecting" | "connected" | "reconnecting" | "closed"
  >("closed");
  const [pageError, setPageError] = useState<string | null>(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [isCancelling, setIsCancelling] = useState(false);
  const [isRetrying, setIsRetrying] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [streamNonce, setStreamNonce] = useState(0);
  const [sidebarRefresh, setSidebarRefresh] = useState(0);
  const lastEventIdRef = useRef(0);
  const prevResearchIdRef = useRef<string | null>(null);
  const retryingRef = useRef(false);

  useEffect(() => {
    if (authLoading || !accessToken) {
      return;
    }

    let disposed = false;
    const isNewResearchSession = prevResearchIdRef.current !== researchId;
    prevResearchIdRef.current = researchId;

    if (isNewResearchSession) {
      lastEventIdRef.current = 0;
      setInitialLoading(true);
      setEvents([]);
      setResultData(null);
      setLatestFeedback(null);
    }
    setPageError(null);
    setStreamState("connecting");

    const syncStatusAndResult = async () => {
      const token = await getAccessToken();
      if (!token || disposed) return;

      try {
        const current = await fetchResearchStatus(token, researchId);
        if (disposed) return;
        setStatusData(current);
        setInitialLoading(false);

        if (current.status === "completed") {
          const finalResult = await fetchResearchResult(token, researchId);
          if (disposed) return;
          setResultData(finalResult);
          setStreamState("closed");
          setSidebarRefresh((prev) => prev + 1);
        } else if (
          current.status === "failed" ||
          current.status === "cancelled" ||
          current.status === "interrupted"
        ) {
          setStreamState("closed");
          setSidebarRefresh((prev) => prev + 1);
        }
      } catch (err) {
        if (disposed) return;
        setInitialLoading(false);
        setPageError(
          err instanceof ApiError
            ? err.message
            : "Unable to load research session."
        );
        setStreamState("closed");
      }
    };

    void syncStatusAndResult();

    const closeStream = connectResearchStream(researchId, {
      getAccessToken,
      lastEventId: lastEventIdRef.current,
      onOpen: () => {
        if (!disposed) setStreamState("connected");
      },
      onEvent: (event) => {
        if (disposed) return;
        lastEventIdRef.current = Math.max(lastEventIdRef.current, event.id);
        setEvents((prev) =>
          prev.some((existing) => existing.id === event.id)
            ? prev
            : [...prev, event]
        );

        const meta = event.metadata || {};
        if (
          event.event_type === "reviewer_completed" &&
          typeof meta.revision_feedback === "string" &&
          meta.revision_feedback.trim()
        ) {
          setLatestFeedback(meta.revision_feedback);
        }

        setStatusData((prev) => {
          if (!prev) return prev;
          const nextStates = { ...prev.agent_states };
          let nextCurrent = prev.current_agent;
          let nextSourceCount = prev.source_count;
          let nextRevisionCount = prev.revision_count;
          let nextScore = prev.latest_score;
          let nextDecision = prev.latest_decision;
          let nextFinalStatus = prev.final_status;
          let nextError = prev.error;
          let nextEvidenceSaved = prev.evidence_saved ?? false;
          let nextRecoverable = prev.recoverable ?? false;
          let nextRetryCount = prev.retry_count ?? 0;

          if (event.event_type === "researcher_started") {
            nextCurrent = "researcher";
            nextStates.researcher = "running";
          } else if (event.event_type === "researcher_completed") {
            nextStates.researcher = "completed";
            if (typeof meta.source_count === "number") {
              nextSourceCount = meta.source_count;
            }
            if (typeof meta.evidence_saved === "boolean") {
              nextEvidenceSaved = meta.evidence_saved;
            }
          } else if (event.event_type === "retry_started") {
            nextCurrent = "writer";
            nextStates.researcher = "completed";
            nextStates.writer = "running";
            nextStates.reviewer = "pending";
            nextError = null;
            nextFinalStatus = null;
            nextRecoverable = false;
            nextEvidenceSaved = true;
            if (typeof meta.retry_count === "number") {
              nextRetryCount = meta.retry_count;
            }
          } else if (event.event_type === "writer_started") {
            nextCurrent = "writer";
            nextStates.writer = "running";
          } else if (event.event_type === "writer_completed") {
            nextStates.writer = "completed";
            if (typeof meta.revision_count === "number") {
              nextRevisionCount = meta.revision_count;
            }
          } else if (event.event_type === "reviewer_started") {
            nextCurrent = "reviewer";
            nextStates.reviewer = "running";
          } else if (event.event_type === "reviewer_completed") {
            nextStates.reviewer = "completed";
            if (typeof meta.score === "number") {
              nextScore = meta.score;
            }
            if (typeof meta.decision === "string") {
              nextDecision = meta.decision;
            }
          } else if (event.event_type === "research_completed") {
            nextCurrent = null;
            if (typeof meta.final_status === "string") {
              nextFinalStatus = meta.final_status;
              if (meta.final_status === "REVIEW_FAILED") {
                nextStates.reviewer = "failed";
                nextRecoverable = nextEvidenceSaved;
              } else if (meta.final_status === "APPROVED") {
                nextRecoverable = false;
              }
            }
          } else if (event.event_type === "research_failed") {
            nextCurrent = null;
            if (
              typeof meta.failed_agent === "string" &&
              (meta.failed_agent === "researcher" ||
                meta.failed_agent === "writer" ||
                meta.failed_agent === "reviewer")
            ) {
              nextStates[meta.failed_agent] = "failed";
            }
            if (typeof meta.error === "string") {
              nextError = meta.error;
            }
            if (typeof meta.evidence_saved === "boolean") {
              nextEvidenceSaved = meta.evidence_saved;
            }
            if (typeof meta.recoverable === "boolean") {
              nextRecoverable = meta.recoverable;
            }
          }

          return {
            ...prev,
            status: event.status,
            stage: event.stage ?? prev.stage,
            current_agent: nextCurrent,
            agent_states: nextStates,
            source_count: nextSourceCount,
            evidence_saved: nextEvidenceSaved,
            recoverable: nextRecoverable,
            retry_count: nextRetryCount,
            revision_count: nextRevisionCount,
            latest_score: nextScore,
            latest_decision: nextDecision,
            final_status: nextFinalStatus,
            error: nextError,
            updated_at: event.timestamp,
          };
        });

        if (
          event.event_type === "research_completed" ||
          event.event_type === "research_failed"
        ) {
          void syncStatusAndResult();
        }
      },
      onError: (willRetry, msg) => {
        if (disposed) return;
        setStreamState(willRetry ? "reconnecting" : "closed");
        if (!willRetry && msg) {
          setPageError((prev) => prev ?? msg);
        }
        void syncStatusAndResult();
      },
      onClose: () => {
        if (!disposed) {
          setStreamState("closed");
          void syncStatusAndResult();
        }
      },
    });

    return () => {
      disposed = true;
      closeStream();
    };
  }, [authLoading, accessToken, researchId, getAccessToken, streamNonce]);

  const handleCancel = async () => {
    const token = await getAccessToken();
    if (!token) return;
    setIsCancelling(true);
    try {
      const updated = await cancelResearch(token, researchId);
      setStatusData(updated);
      setSidebarRefresh((prev) => prev + 1);
    } catch {
      // Status sync will reconcile.
    } finally {
      setIsCancelling(false);
    }
  };

  const handleRetry = async () => {
    if (isRetrying || retryingRef.current) return;
    const token = await getAccessToken();
    if (!token) return;
    retryingRef.current = true;
    setIsRetrying(true);
    setPageError(null);
    try {
      const accepted = await retryResearch(token, researchId);
      setStatusData((prev) =>
        prev
          ? {
              ...prev,
              status: accepted.status,
              stage: accepted.stage ?? "GENERATING",
              retry_count: accepted.retry_count ?? (prev.retry_count ?? 0) + 1,
              current_agent: "writer",
              agent_states: {
                researcher: "completed",
                writer: "running",
                reviewer: "pending",
              },
              recoverable: false,
              final_status: null,
              error: null,
            }
          : prev
      );
      setStreamNonce((prev) => prev + 1);
    } catch (err) {
      setPageError(
        err instanceof ApiError
          ? err.message
          : "Unable to retry generation for this session."
      );
    } finally {
      retryingRef.current = false;
      setIsRetrying(false);
    }
  };

  const handleDelete = async () => {
    const token = await getAccessToken();
    if (!token) return;
    setIsDeleting(true);
    setPageError(null);
    try {
      await deleteResearchSession(token, researchId);
      router.push("/history");
      router.refresh();
    } catch (err) {
      setPageError(
        err instanceof ApiError ? err.message : "Unable to delete session."
      );
      setIsDeleting(false);
    }
  };

  const isActive =
    statusData?.status === "queued" || statusData?.status === "running";

  return (
    <AppShell
      breadcrumb="Research Report"
      backHref="/history"
      backLabel="Research History"
      refreshTrigger={sidebarRefresh}
    >
      <div className="w-full max-w-[1440px] space-y-6 min-w-0">
        {initialLoading && (
          <div className="rf-card rounded-2xl p-10 flex items-center justify-center gap-2.5 text-[15px] text-slate-500">
            <Loader2 className="h-5 w-5 animate-spin text-indigo-600" />
            Loading research session...
          </div>
        )}

        {pageError && (
          <div
            role="alert"
            className="rounded-2xl border border-rose-200 bg-rose-50 p-5 text-[14.5px] text-rose-800 space-y-2.5"
          >
            <div className="flex items-start gap-2.5 font-medium">
              <AlertCircle className="h-5 w-5 shrink-0 mt-0.5 text-rose-600" />
              <span className="break-words">{pageError}</span>
            </div>
            <Link
              href="/history"
              className="inline-block text-[14px] font-semibold text-rose-900 underline"
            >
              Return to Research History
            </Link>
          </div>
        )}

        {statusData && (
          <>
            <div className="flex items-center justify-end">
              {!isActive && (
                <button
                  type="button"
                  onClick={() => void handleDelete()}
                  disabled={isDeleting}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-[13.5px] font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50 transition-colors"
                >
                  {isDeleting ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Trash2 className="h-4 w-4" />
                  )}
                  Delete Session
                </button>
              )}
            </div>

            <AgentPipeline
              statusData={statusData}
              events={events}
              streamState={streamState}
              latestFeedback={latestFeedback}
              onCancel={handleCancel}
              isCancelling={isCancelling}
              onRetry={handleRetry}
              isRetrying={isRetrying}
            />
          </>
        )}

        {resultData && <ReportViewer result={resultData} />}
      </div>
    </AppShell>
  );
}
