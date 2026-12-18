"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Menu } from "lucide-react";
import {
  ApiError,
  cancelResearch,
  connectResearchStream,
  fetchHealth,
  fetchResearchResult,
  fetchResearchStatus,
  startResearch,
} from "@/lib/api";
import type {
  HealthResponse,
  ResearchEvent,
  ResearchResultResponse,
  ResearchStatusResponse,
  SessionHistoryItem,
} from "@/lib/types";
import { Sidebar } from "@/components/dashboard/Sidebar";
import { TopicForm } from "@/components/research/TopicForm";
import { AgentPipeline } from "@/components/agents/AgentPipeline";
import { ReportViewer } from "@/components/report/ReportViewer";

const SESSION_STORAGE_KEY = "researchflow_session_history_v1";

export function ResearchDashboard() {
  const [activeView, setActiveView] = useState<"dashboard" | "workspace">(
    "dashboard"
  );
  const [activeResearchId, setActiveResearchId] = useState<string | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [history, setHistory] = useState<SessionHistoryItem[]>([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const [statusData, setStatusData] = useState<ResearchStatusResponse | null>(
    null
  );
  const [resultData, setResultData] = useState<ResearchResultResponse | null>(
    null
  );
  const [workspaceError, setWorkspaceError] = useState<string | null>(null);
  const [events, setEvents] = useState<ResearchEvent[]>([]);
  const [latestFeedback, setLatestFeedback] = useState<string | null>(null);
  const [streamState, setStreamState] = useState<
    "connecting" | "connected" | "reconnecting" | "closed"
  >("closed");
  const [isCancelling, setIsCancelling] = useState(false);

  const loadHealth = useCallback(async () => {
    try {
      const data = await fetchHealth();
      setHealth(data);
      setHealthError(null);
    } catch (err) {
      setHealth(null);
      setHealthError(
        err instanceof Error ? err.message : "Backend API unreachable."
      );
    }
  }, []);

  // Load current-tab session history and backend health on mount.
  useEffect(() => {
    try {
      const raw = window.sessionStorage.getItem(SESSION_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as SessionHistoryItem[];
        if (Array.isArray(parsed)) {
          setHistory(parsed);
        }
      }
    } catch {
      // Ignore storage access failures.
    }
    void loadHealth();
  }, [loadHealth]);

  const persistHistory = useCallback((next: SessionHistoryItem[]) => {
    setHistory(next);
    try {
      window.sessionStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage quota/access errors.
    }
  }, []);

  const updateHistoryItem = useCallback(
    (researchId: string, patch: Partial<SessionHistoryItem>) => {
      setHistory((prev) => {
        const updated = prev.map((item) =>
          item.research_id === researchId ? { ...item, ...patch } : item
        );
        try {
          window.sessionStorage.setItem(
            SESSION_STORAGE_KEY,
            JSON.stringify(updated)
          );
        } catch {
          // Ignore storage errors.
        }
        return updated;
      });
    },
    []
  );

  // Connect to status + SSE stream whenever a research job is selected.
  useEffect(() => {
    if (!activeResearchId) {
      return;
    }

    let disposed = false;
    setEvents([]);
    setResultData(null);
    setWorkspaceError(null);
    setLatestFeedback(null);
    setStreamState("connecting");

    const syncStatusAndResult = async () => {
      try {
        const current = await fetchResearchStatus(activeResearchId);
        if (disposed) return;
        setStatusData(current);
        updateHistoryItem(activeResearchId, {
          status: current.status,
          final_status: current.final_status,
          latest_score: current.latest_score,
        });

        if (current.status === "completed") {
          const finalResult = await fetchResearchResult(activeResearchId);
          if (disposed) return;
          setResultData(finalResult);
          setStreamState("closed");
          updateHistoryItem(activeResearchId, {
            status: "completed",
            final_status: finalResult.final_status,
            latest_score: finalResult.latest_score,
          });
        } else if (
          current.status === "failed" ||
          current.status === "cancelled"
        ) {
          setStreamState("closed");
        }
      } catch (err) {
        if (disposed) return;
        setWorkspaceError(
          err instanceof ApiError
            ? err.message
            : "Failed to load research job status."
        );
        setStreamState("closed");
      }
    };

    void syncStatusAndResult();

    const closeStream = connectResearchStream(activeResearchId, {
      onOpen: () => {
        if (!disposed) setStreamState("connected");
      },
      onEvent: (event) => {
        if (disposed) return;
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

          if (event.event_type === "researcher_started") {
            nextCurrent = "researcher";
            nextStates.researcher = "running";
          } else if (event.event_type === "researcher_completed") {
            nextStates.researcher = "completed";
            if (typeof meta.source_count === "number") {
              nextSourceCount = meta.source_count;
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
          }

          return {
            ...prev,
            status: event.status,
            current_agent: nextCurrent,
            agent_states: nextStates,
            source_count: nextSourceCount,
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
      onError: (willRetry) => {
        if (disposed) return;
        setStreamState(willRetry ? "reconnecting" : "closed");
        void syncStatusAndResult();
      },
    });

    return () => {
      disposed = true;
      closeStream();
    };
  }, [activeResearchId, updateHistoryItem]);

  const handleSubmitTopic = async (topic: string) => {
    setIsSubmitting(true);
    setSubmitError(null);
    try {
      const created = await startResearch(topic);
      const entry: SessionHistoryItem = {
        research_id: created.research_id,
        topic: created.topic,
        created_at: created.created_at,
        status: created.status,
        final_status: null,
        latest_score: null,
      };
      persistHistory([entry, ...history]);
      setActiveResearchId(created.research_id);
      setActiveView("workspace");
      void loadHealth();
    } catch (err) {
      setSubmitError(
        err instanceof Error ? err.message : "Failed to start research job."
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleCancelJob = async () => {
    if (!activeResearchId) return;
    setIsCancelling(true);
    try {
      const updated = await cancelResearch(activeResearchId);
      setStatusData(updated);
      updateHistoryItem(activeResearchId, { status: updated.status });
    } catch {
      // Status sync will reconcile if job already finished.
    } finally {
      setIsCancelling(false);
    }
  };

  const handleSelectSession = (researchId: string) => {
    setActiveResearchId(researchId);
    setActiveView("workspace");
  };

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      <Sidebar
        activeView={activeView}
        activeResearchId={activeResearchId}
        history={history}
        health={health}
        healthError={healthError}
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
        onSelectDashboard={() => {
          setActiveView("dashboard");
          void loadHealth();
        }}
        onNewResearch={() => {
          setSubmitError(null);
          setActiveView("dashboard");
          void loadHealth();
        }}
        onSelectSession={handleSelectSession}
        onClearHistory={() => persistHistory([])}
      />

      <div className="flex-1 flex flex-col min-w-0">
        {/* Top bar (mobile menu + breadcrumb) */}
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white/95 backdrop-blur-xs px-4 sm:px-8 py-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
              className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50 lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            {activeView === "workspace" ? (
              <button
                type="button"
                onClick={() => {
                  setActiveView("dashboard");
                  void loadHealth();
                }}
                className="inline-flex items-center gap-1.5 text-xs sm:text-sm font-medium text-slate-600 hover:text-slate-900"
              >
                <ArrowLeft className="h-4 w-4" />
                Back to Dashboard
              </button>
            ) : (
              <span className="text-xs sm:text-sm font-medium text-slate-600">
                Dashboard
              </span>
            )}
          </div>

          <div className="text-xs text-slate-500">
            Phase 3 • Three-Agent LangGraph Platform
          </div>
        </header>

        <main className="flex-1 px-4 sm:px-8 py-6 sm:py-8">
          {activeView === "dashboard" ? (
            <TopicForm
              isSubmitting={isSubmitting}
              apiError={submitError}
              recentHistory={history}
              onSubmitTopic={handleSubmitTopic}
              onSelectSession={handleSelectSession}
            />
          ) : (
            <div className="mx-auto max-w-6xl space-y-6">
              {workspaceError && (
                <div
                  role="alert"
                  className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
                >
                  {workspaceError}
                </div>
              )}

              <AgentPipeline
                statusData={statusData}
                events={events}
                streamState={streamState}
                latestFeedback={latestFeedback}
                onCancel={handleCancelJob}
                isCancelling={isCancelling}
              />

              {resultData && <ReportViewer result={resultData} />}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
