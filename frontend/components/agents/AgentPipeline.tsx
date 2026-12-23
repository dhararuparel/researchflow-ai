"use client";

import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  Database,
  FilePenLine,
  Loader2,
  Radio,
  RefreshCw,
  RotateCcw,
  Search,
  StopCircle,
  XCircle,
} from "lucide-react";
import type {
  AgentPhaseStatus,
  ResearchEvent,
  ResearchStatusResponse,
} from "@/lib/types";
import { formatTimestamp } from "@/lib/utils";
import { Badge, statusToVariant } from "@/components/ui/Badge";

interface AgentPipelineProps {
  statusData: ResearchStatusResponse | null;
  events: ResearchEvent[];
  streamState: "connecting" | "connected" | "reconnecting" | "closed";
  latestFeedback: string | null;
  onCancel: () => void;
  isCancelling: boolean;
  onRetry?: () => void;
  isRetrying?: boolean;
}

function AgentStatusPill({ status }: { status: AgentPhaseStatus }) {
  switch (status) {
    case "completed":
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200/80 px-2.5 py-0.5 text-[12.5px] font-semibold text-emerald-700 shrink-0">
          <CheckCircle2 className="h-3.5 w-3.5" />
          Done
        </span>
      );
    case "running":
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 border border-indigo-200/80 px-2.5 py-0.5 text-[12.5px] font-semibold text-indigo-700 shrink-0">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          Running
        </span>
      );
    case "failed":
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 border border-rose-200/80 px-2.5 py-0.5 text-[12.5px] font-semibold text-rose-700 shrink-0">
          <XCircle className="h-3.5 w-3.5" />
          Failed
        </span>
      );
    default:
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 border border-slate-200/80 px-2.5 py-0.5 text-[12.5px] font-medium text-slate-600 shrink-0">
          <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
          Pending
        </span>
      );
  }
}

export function AgentPipeline({
  statusData,
  events,
  streamState,
  latestFeedback,
  onCancel,
  isCancelling,
  onRetry,
  isRetrying = false,
}: AgentPipelineProps) {
  if (!statusData) {
    return null;
  }

  const isActive =
    statusData.status === "queued" || statusData.status === "running";
  const stageLabel = statusData.stage || statusData.status.toUpperCase();
  const isFailureOrReviewFailed =
    !isActive &&
    (statusData.status === "failed" ||
      statusData.status === "interrupted" ||
      statusData.final_status === "REVIEW_FAILED" ||
      statusData.stage === "FAILED" ||
      statusData.stage === "REVIEW_FAILED" ||
      statusData.stage === "INTERRUPTED");
  const isTransientGeminiNotice =
    Boolean(
      statusData.error &&
        /503|429|unavailable|rate limit|transient|overloaded/i.test(
          statusData.error
        )
    ) || statusData.final_status === "REVIEW_FAILED";

  const researcherState = statusData.agent_states.researcher;
  const writerState = statusData.agent_states.writer;
  const reviewerState = statusData.agent_states.reviewer;

  const progressUnits =
    (researcherState === "completed" ? 1 : researcherState === "running" ? 0.5 : 0) +
    (writerState === "completed" ? 1 : writerState === "running" ? 0.5 : 0) +
    (reviewerState === "completed" ? 1 : reviewerState === "running" ? 0.5 : 0);
  const progressPercent = Math.round((progressUnits / 3) * 100);

  return (
    <div className="space-y-5 min-w-0">
      {/* Header bar */}
      <div className="rf-card rounded-2xl p-5 sm:p-6 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
          <div className="space-y-2 min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <Badge
                label={stageLabel}
                variant={statusToVariant(stageLabel)}
              />
              {statusData.final_status &&
                statusData.final_status !== stageLabel && (
                  <Badge
                    label={statusData.final_status}
                    variant={statusToVariant(statusData.final_status)}
                  />
                )}
              <span className="inline-flex items-center gap-1.5 text-[13px] text-slate-500">
                <Radio
                  className={`h-3.5 w-3.5 ${
                    streamState === "connected"
                      ? "text-emerald-600"
                      : streamState === "reconnecting"
                      ? "text-amber-600"
                      : "text-slate-400"
                  }`}
                />
                SSE: {streamState}
              </span>
              <span className="text-[13px] text-slate-400 font-mono">
                ID: {statusData.research_id.slice(0, 8)}
              </span>
            </div>
            <h1 className="text-[24px] sm:text-[32px] font-semibold tracking-[-0.03em] leading-snug text-slate-900 break-words">
              {statusData.topic}
            </h1>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-[13px] text-slate-700">
              Revisions:{" "}
              <span className="font-semibold text-slate-900">
                {statusData.revision_count}/{statusData.max_revisions}
              </span>
            </div>
            {(statusData.retry_count ?? 0) > 0 && (
              <div className="rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-[13px] text-indigo-800">
                Retries:{" "}
                <span className="font-semibold">{statusData.retry_count}</span>
              </div>
            )}
            {isActive && (
              <button
                type="button"
                onClick={onCancel}
                disabled={isCancelling}
                className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-[13.5px] font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50 transition-colors"
              >
                <StopCircle className="h-4 w-4" />
                {isCancelling ? "Cancelling..." : "Cancel"}
              </button>
            )}
          </div>
        </div>

        {/* Subtle pipeline progress bar */}
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-[13.5px] text-slate-600">
            <span className="font-medium">Workflow Progress</span>
            <span className="font-mono text-[13px] font-semibold text-slate-700 tabular-nums">{progressPercent}%</span>
          </div>
          <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-500 ${
                statusData.status === "failed" || statusData.status === "interrupted"
                  ? "bg-amber-500"
                  : progressPercent === 100
                  ? "bg-emerald-500"
                  : "bg-indigo-600"
              }`}
              style={{ width: `${Math.max(progressPercent, isActive ? 8 : 0)}%` }}
            />
          </div>
        </div>

        {isFailureOrReviewFailed && (
          <div
            role="alert"
            className="rounded-xl border border-amber-200 bg-amber-50/85 p-4 text-[14px] text-amber-950 space-y-3"
          >
            <div className="flex items-start gap-2.5 min-w-0">
              <AlertTriangle className="h-5 w-5 shrink-0 mt-0.5 text-amber-700" />
              <div className="space-y-1 min-w-0">
                <p className="font-semibold text-amber-950">
                  {statusData.final_status === "REVIEW_FAILED"
                    ? "Reviewer evaluation failed — report preserved as unapproved"
                    : isTransientGeminiNotice
                    ? "Gemini was temporarily unavailable during generation"
                    : statusData.status === "interrupted"
                    ? "Research session was interrupted before completion"
                    : "Research workflow stopped before completion"}
                </p>
                {statusData.error && (
                  <p className="text-amber-900 break-words leading-relaxed">{statusData.error}</p>
                )}
              </div>
            </div>

            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 rounded-xl border border-amber-200/90 bg-white/90 px-4 py-3">
              <div className="flex items-start gap-2.5 text-[13.5px] text-slate-700 min-w-0">
                <Database
                  className={`h-4.5 w-4.5 shrink-0 mt-0.5 ${
                    statusData.evidence_saved ? "text-emerald-600" : "text-slate-400"
                  }`}
                />
                <span className="break-words leading-snug">
                  {statusData.evidence_saved && statusData.recoverable
                    ? `Tavily research evidence saved (${statusData.source_count} source${
                        statusData.source_count === 1 ? "" : "s"
                      }). Retry reuses saved evidence without repeating web search.`
                    : statusData.evidence_saved
                    ? `Tavily research evidence is preserved (${statusData.source_count} source${
                        statusData.source_count === 1 ? "" : "s"
                      }), but the maximum generation retry limit has been reached. Start a new research run to generate again.`
                    : "Tavily research evidence was not saved before this failure. Generation retry is unavailable — please start a new research run."}
                </span>
              </div>

              {statusData.recoverable && onRetry && (
                <button
                  type="button"
                  onClick={onRetry}
                  disabled={isRetrying || isActive}
                  className="inline-flex w-full sm:w-auto shrink-0 items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-[14px] font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                >
                  {isRetrying ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <RotateCcw className="h-4 w-4" />
                  )}
                  {isRetrying ? "Retrying Generation..." : "Retry Generation"}
                </button>
              )}
            </div>
          </div>
        )}

        {!isFailureOrReviewFailed && statusData.error && (
          <div
            role="alert"
            className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-[14.5px] text-rose-800 break-words"
          >
            {statusData.error}
          </div>
        )}
      </div>

      {/* Three-Agent Pipeline Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {/* Researcher */}
        <div
          className={`min-w-0 rounded-2xl border border-t-2 p-5 bg-white transition-all duration-200 shadow-xs ${
            researcherState === "running"
              ? "border-sky-300 border-t-sky-500 ring-2 ring-sky-100"
              : researcherState === "completed"
              ? "border-slate-200/90 border-t-sky-500/80"
              : researcherState === "failed"
              ? "border-rose-300 border-t-rose-500"
              : "border-slate-200/90 border-t-slate-200"
          }`}
        >
          <div className="flex items-center justify-between gap-2 mb-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-200/80">
                <Search className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <span className="block text-[17px] font-semibold text-slate-900 leading-tight">
                  1. Researcher
                </span>
                <span className="block text-[13px] text-slate-500">Web Evidence</span>
              </div>
            </div>
            <AgentStatusPill status={researcherState} />
          </div>
          <p className="text-[14.5px] text-slate-600 mb-4 leading-relaxed">
            {researcherState === "running"
              ? "Searching the web via Tavily..."
              : researcherState === "completed"
              ? "Web evidence retrieval completed."
              : researcherState === "failed"
              ? "Web search failed."
              : "Waiting to start."}
          </p>
          <div className="flex items-center justify-between text-[13.5px] border-t border-slate-100 pt-3">
            <span className="text-slate-500">Sources retrieved</span>
            <span className="font-semibold text-slate-900 tabular-nums">
              {statusData.source_count}
            </span>
          </div>
        </div>

        {/* Writer */}
        <div
          className={`min-w-0 rounded-2xl border border-t-2 p-5 bg-white transition-all duration-200 shadow-xs ${
            writerState === "running"
              ? "border-indigo-300 border-t-indigo-600 ring-2 ring-indigo-100"
              : writerState === "completed"
              ? "border-slate-200/90 border-t-indigo-500/80"
              : writerState === "failed"
              ? "border-rose-300 border-t-rose-500"
              : "border-slate-200/90 border-t-slate-200"
          }`}
        >
          <div className="flex items-center justify-between gap-2 mb-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-200/80">
                <FilePenLine className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <span className="block text-[17px] font-semibold text-slate-900 leading-tight">
                  2. Writer
                </span>
                <span className="block text-[13px] text-slate-500">Report Synthesis</span>
              </div>
            </div>
            <AgentStatusPill status={writerState} />
          </div>
          <p className="text-[14.5px] text-slate-600 mb-4 leading-relaxed">
            {writerState === "running"
              ? statusData.revision_count > 0 || latestFeedback
                ? "Revising report from Reviewer feedback..."
                : "Synthesizing initial research report..."
              : writerState === "completed"
              ? "Report draft generated."
              : writerState === "failed"
              ? "Report generation failed."
              : "Waiting for Researcher sources."}
          </p>
          <div className="flex items-center justify-between text-[13.5px] border-t border-slate-100 pt-3">
            <span className="text-slate-500">Revision count</span>
            <span className="font-semibold text-slate-900 tabular-nums">
              {statusData.revision_count} / {statusData.max_revisions}
            </span>
          </div>
        </div>

        {/* Reviewer */}
        <div
          className={`min-w-0 rounded-2xl border border-t-2 p-5 bg-white transition-all duration-200 shadow-xs ${
            reviewerState === "running"
              ? "border-emerald-300 border-t-emerald-600 ring-2 ring-emerald-100"
              : reviewerState === "completed"
              ? "border-slate-200/90 border-t-emerald-500/80"
              : reviewerState === "failed"
              ? "border-rose-300 border-t-rose-500"
              : "border-slate-200/90 border-t-slate-200"
          }`}
        >
          <div className="flex items-center justify-between gap-2 mb-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-200/80">
                <ClipboardCheck className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <span className="block text-[17px] font-semibold text-slate-900 leading-tight">
                  3. Reviewer
                </span>
                <span className="block text-[13px] text-slate-500">Quality &amp; Citations</span>
              </div>
            </div>
            <AgentStatusPill status={reviewerState} />
          </div>
          <p className="text-[14.5px] text-slate-600 mb-4 leading-relaxed">
            {reviewerState === "running"
              ? "Evaluating consistency & citations..."
              : reviewerState === "completed"
              ? statusData.latest_decision
                ? `Decision: ${statusData.latest_decision}`
                : "Evaluation completed."
              : reviewerState === "failed"
              ? "Review failed."
              : "Waiting for Writer draft."}
          </p>
          <div className="flex items-center justify-between text-[13.5px] border-t border-slate-100 pt-3">
            <span className="text-slate-500">Latest score</span>
            <span className="font-semibold text-slate-900 tabular-nums">
              {statusData.latest_score !== null
                ? `${statusData.latest_score}/10`
                : "—"}
            </span>
          </div>
        </div>
      </div>

      {/* Revision feedback banner when revising */}
      {latestFeedback && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50/75 p-5 text-[14.5px] text-amber-950">
          <div className="flex items-center gap-2 font-semibold mb-1.5">
            <RefreshCw className="h-4 w-4 text-amber-700" />
            Latest Reviewer Feedback
          </div>
          <p className="text-amber-900 leading-relaxed break-words">{latestFeedback}</p>
        </div>
      )}

      {/* Live SSE event timeline */}
      <div className="rf-card rounded-2xl p-5 sm:p-6">
        <div className="flex items-center justify-between mb-3.5">
          <h3 className="text-[13px] font-semibold uppercase tracking-wider text-slate-500">
            Live Execution Trace
          </h3>
          <span className="text-[13.5px] text-slate-500 font-medium tabular-nums">
            {events.length} event{events.length === 1 ? "" : "s"}
          </span>
        </div>

        {events.length === 0 ? (
          <p className="text-[14.5px] text-slate-500">
            Waiting for live SSE events from the workflow...
          </p>
        ) : (
          <ol className="space-y-2 max-h-64 overflow-y-auto pr-1">
            {events.map((event) => {
              const dotColor = event.event_type.includes("failed")
                ? "bg-rose-500"
                : event.event_type.includes("researcher")
                ? "bg-sky-500"
                : event.event_type.includes("reviewer")
                ? "bg-emerald-500"
                : "bg-indigo-500";
              return (
                <li
                  key={event.id}
                  className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-1 sm:gap-3 rounded-xl bg-slate-50/90 border border-slate-100 px-3.5 py-2.5 text-[14px] min-w-0"
                >
                  <div className="space-y-0.5 min-w-0">
                    <div className="flex items-center gap-2">
                      <span className={`h-2 w-2 rounded-full shrink-0 ${dotColor}`} />
                      <span className="font-mono text-[12.5px] font-semibold text-slate-800">
                        {event.event_type}
                      </span>
                    </div>
                    <p className="text-slate-600 pl-4 break-words leading-snug">{event.message}</p>
                  </div>
                  <span className="shrink-0 pl-4 sm:pl-0 font-mono text-[12.5px] text-slate-400">
                    {formatTimestamp(event.timestamp)}
                  </span>
                </li>
              );
            })}
          </ol>
        )}
      </div>
    </div>
  );
}
