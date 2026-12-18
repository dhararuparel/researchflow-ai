"use client";

import React, { useState } from "react";
import { AlertCircle, ArrowRight, Loader2, Sparkles } from "lucide-react";
import type { SessionHistoryItem } from "@/lib/types";
import { formatShortDateTime } from "@/lib/utils";
import { Badge, statusToVariant } from "@/components/ui/Badge";

const EXAMPLE_TOPICS = [
  "Recent advances in sodium-ion batteries for grid energy storage",
  "Current challenges and breakthroughs in green hydrogen electrolysis",
  "Enterprise adoption of small language models vs frontier models in 2025",
  "CRISPR base editing clinical trial progress and safety limitations",
];

interface TopicFormProps {
  isSubmitting: boolean;
  apiError: string | null;
  recentHistory: SessionHistoryItem[];
  onSubmitTopic: (topic: string) => Promise<void>;
  onSelectSession: (researchId: string) => void;
}

export function TopicForm({
  isSubmitting,
  apiError,
  recentHistory,
  onSubmitTopic,
  onSelectSession,
}: TopicFormProps) {
  const [topic, setTopic] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = topic.trim();

    if (!cleaned) {
      setValidationError("Please enter a research topic.");
      return;
    }
    if (cleaned.length < 3) {
      setValidationError("Research topic must be at least 3 characters.");
      return;
    }
    if (cleaned.length > 300) {
      setValidationError("Research topic must be 300 characters or fewer.");
      return;
    }

    setValidationError(null);
    await onSubmitTopic(cleaned);
  };

  const displayError = validationError || apiError;

  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <div className="space-y-2">
        <div className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-medium text-blue-700">
          <Sparkles className="h-3.5 w-3.5" />
          LangGraph Three-Agent Workflow
        </div>
        <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-slate-900">
          Research Intelligence Workspace
        </h1>
        <p className="text-sm sm:text-base text-slate-600 max-w-2xl">
          Submit a research topic to run the Researcher (Tavily search), Writer
          (Gemini synthesis), and Reviewer (consistency &amp; citation check)
          agents with up to two automated revision cycles.
        </p>
      </div>

      {/* Topic submission card */}
      <form
        onSubmit={handleSubmit}
        className="rounded-xl border border-slate-200 bg-white p-5 sm:p-6 shadow-xs space-y-4"
      >
        <div className="space-y-2">
          <label
            htmlFor="research-topic-input"
            className="block text-sm font-medium text-slate-800"
          >
            Research Topic
          </label>
          <textarea
            id="research-topic-input"
            rows={3}
            value={topic}
            onChange={(e) => {
              setTopic(e.target.value);
              if (validationError) setValidationError(null);
            }}
            placeholder="e.g. Recent advances in sodium-ion batteries for grid energy storage"
            maxLength={300}
            disabled={isSubmitting}
            className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20 disabled:bg-slate-50 disabled:text-slate-500"
          />
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>Minimum 3 characters, maximum 300 characters.</span>
            <span>{topic.trim().length}/300</span>
          </div>
        </div>

        {displayError && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800"
          >
            <AlertCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-600" />
            <span>{displayError}</span>
          </div>
        )}

        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pt-1">
          <span className="text-xs text-slate-500">
            Live progress streams via Server-Sent Events (SSE).
          </span>
          <button
            type="submit"
            disabled={isSubmitting}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-medium text-white shadow-xs hover:bg-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500/40 disabled:cursor-not-allowed disabled:opacity-60 transition-colors"
          >
            {isSubmitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Starting Research...
              </>
            ) : (
              <>
                Start Research
                <ArrowRight className="h-4 w-4" />
              </>
            )}
          </button>
        </div>
      </form>

      {/* Example topics */}
      <div className="space-y-3">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          Example Research Topics
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          {EXAMPLE_TOPICS.map((example) => (
            <button
              key={example}
              type="button"
              disabled={isSubmitting}
              onClick={() => {
                setTopic(example);
                setValidationError(null);
              }}
              className="rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-left text-xs sm:text-sm text-slate-700 hover:border-blue-300 hover:bg-blue-50/40 transition-colors disabled:opacity-50"
            >
              {example}
            </button>
          ))}
        </div>
      </div>

      {/* Recent session runs */}
      {recentHistory.length > 0 && (
        <div className="space-y-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Recent Research Sessions (Current Session Only)
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {recentHistory.slice(0, 4).map((item) => {
              const badgeLabel = item.final_status || item.status;
              return (
                <button
                  key={item.research_id}
                  type="button"
                  onClick={() => onSelectSession(item.research_id)}
                  className="rounded-xl border border-slate-200 bg-white p-4 text-left hover:border-blue-300 hover:shadow-xs transition-all"
                >
                  <div className="text-sm font-medium text-slate-900 line-clamp-2 mb-2">
                    {item.topic}
                  </div>
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <Badge
                      label={badgeLabel}
                      variant={statusToVariant(badgeLabel)}
                    />
                    <span>
                      {item.latest_score !== null &&
                      item.latest_score !== undefined
                        ? `Score: ${item.latest_score}/10`
                        : formatShortDateTime(item.created_at)}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
