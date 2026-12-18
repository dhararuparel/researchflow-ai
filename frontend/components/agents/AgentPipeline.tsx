"use client";

import React from "react";
import {
  CheckCircle2,
  ClipboardCheck,
  FilePenLine,
  Loader2,
  Radio,
  RefreshCw,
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
}

function AgentStatusIcon({ status }: { status: AgentPhaseStatus }) {
  switch (status) {
    case "completed":
      return <CheckCircle2 className="h-4 w-4 text-emerald-600" />;
    case "running":
      return <Loader2 className="h-4 w-4 text-blue-600 animate-spin" />;
    case "failed":
      return <XCircle className="h-4 w-4 text-rose-600" />;
    default:
      return <span className="h-2.5 w-2.5 rounded-full bg-slate-300" />;
  }
}

export function AgentPipeline({
  statusData,
  events,
  streamState,
  latestFeedback,
  onCancel,
  isCancelling,
}: AgentPipelineProps) {
  if (!statusData) {
    return null;
  }

  const isActive =
    statusData.status === "queued" || statusData.status === "running";

  const researcherState = statusData.agent_states.researcher;
  const writerState = statusData.agent_states.writer;
  const reviewerState = statusData.agent_states.reviewer;

  return (
    <div className="space-y-4">
      {/* Header bar */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Badge
                label={statusData.final_status || statusData.status}
                variant={statusToVariant(
                  statusData.final_status || statusData.status
                )}
              />
              <span className="inline-flex items-center gap-1.5 text-xs text-slate-500">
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
              <span className="text-xs text-slate-400 font-mono">
                ID: {statusData.research_id.slice(0, 8)}
              </span>
            </div>
            <h2 className="text-lg font-semibold text-slate-900">
              {statusData.topic}
            </h2>
          </div>

          <div className="flex items-center gap-2.5">
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-700">
              Revisions:{" "}
              <span className="font-semibold">
                {statusData.revision_count}/{statusData.max_revisions}
              </span>
            </div>
            {isActive && (
              <button
                type="button"
                onClick={onCancel}
                disabled={isCancelling}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-50"
              >
                <StopCircle className="h-3.5 w-3.5" />
                {isCancelling ? "Cancelling..." : "Cancel"}
              </button>
            )}
          </div>
        </div>

        {statusData.error && (
          <div
            role="alert"
            className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800"
          >
            {statusData.error}
          </div>
        )}
      </div>

      {/* Three-Agent Pipeline Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5">
        {/* Researcher */}
        <div
          className={`rounded-xl border p-4 bg-white transition-colors ${
            researcherState === "running"
              ? "border-blue-400 ring-1 ring-blue-100"
              : "border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between mb-2.5">
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-100 text-slate-700">
                <Search className="h-4 w-4" />
              </div>
              <span className="text-sm font-semibold text-slate-900">
                1. Researcher
              </span>
            </div>
            <AgentStatusIcon status={researcherState} />
          </div>
          <p className="text-xs text-slate-600 mb-3">
            {researcherState === "running"
              ? "Searching the web via Tavily..."
              : researcherState === "completed"
              ? "Web evidence retrieval completed."
              : researcherState === "failed"
              ? "Web search failed."
              : "Waiting to start."}
          </p>
          <div className="flex items-center justify-between text-xs border-t border-slate-100 pt-2.5">
            <span className="text-slate-500">Sources retrieved</span>
            <span className="font-semibold text-slate-900">
              {statusData.source_count}
            </span>
          </div>
        </div>

        {/* Writer */}
        <div
          className={`rounded-xl border p-4 bg-white transition-colors ${
            writerState === "running"
              ? "border-blue-400 ring-1 ring-blue-100"
              : "border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between mb-2.5">
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-100 text-slate-700">
                <FilePenLine className="h-4 w-4" />
              </div>
              <span className="text-sm font-semibold text-slate-900">
                2. Writer
              </span>
            </div>
            <AgentStatusIcon status={writerState} />
          </div>
          <p className="text-xs text-slate-600 mb-3">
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
          <div className="flex items-center justify-between text-xs border-t border-slate-100 pt-2.5">
            <span className="text-slate-500">Revision count</span>
            <span className="font-semibold text-slate-900">
              {statusData.revision_count} / {statusData.max_revisions}
            </span>
          </div>
        </div>

        {/* Reviewer */}
        <div
          className={`rounded-xl border p-4 bg-white transition-colors ${
            reviewerState === "running"
              ? "border-blue-400 ring-1 ring-blue-100"
              : "border-slate-200"
          }`}
        >
          <div className="flex items-center justify-between mb-2.5">
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-100 text-slate-700">
                <ClipboardCheck className="h-4 w-4" />
              </div>
              <span className="text-sm font-semibold text-slate-900">
                3. Reviewer
              </span>
            </div>
            <AgentStatusIcon status={reviewerState} />
          </div>
          <p className="text-xs text-slate-600 mb-3">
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
          <div className="flex items-center justify-between text-xs border-t border-slate-100 pt-2.5">
            <span className="text-slate-500">Latest score</span>
            <span className="font-semibold text-slate-900">
              {statusData.latest_score !== null
                ? `${statusData.latest_score}/10`
                : "—"}
            </span>
          </div>
        </div>
      </div>

      {/* Revision feedback banner when revising */}
      {latestFeedback && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs sm:text-sm text-amber-950">
          <div className="flex items-center gap-2 font-semibold mb-1">
            <RefreshCw className="h-3.5 w-3.5 text-amber-700" />
            Latest Reviewer Feedback
          </div>
          <p className="text-amber-900 leading-relaxed">{latestFeedback}</p>
        </div>
      )}

      {/* Live SSE event timeline */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Live Execution Trace
          </h3>
          <span className="text-xs text-slate-400">
            {events.length} event{events.length === 1 ? "" : "s"}
          </span>
        </div>

        {events.length === 0 ? (
          <p className="text-xs text-slate-500">
            Waiting for live SSE events from the workflow...
          </p>
        ) : (
          <ol className="space-y-2 max-h-56 overflow-y-auto pr-1">
            {events.map((event) => (
              <li
                key={event.id}
                className="flex items-start justify-between gap-3 rounded-lg bg-slate-50 px-3 py-2 text-xs"
              >
                <div className="space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-medium text-blue-700">
                      {event.event_type}
                    </span>
                  </div>
                  <p className="text-slate-700">{event.message}</p>
                </div>
                <span className="shrink-0 font-mono text-[11px] text-slate-400">
                  {formatTimestamp(event.timestamp)}
                </span>
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}
