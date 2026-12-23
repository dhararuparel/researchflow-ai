"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowRight,
  ClipboardCheck,
  Clock,
  FilePenLine,
  FileText,
  Loader2,
  Search,
  Sparkles,
} from "lucide-react";
import type { ResearchSessionSummary } from "@/lib/types";
import { formatShortDateTime } from "@/lib/utils";
import { Badge, statusToVariant } from "@/components/ui/Badge";

const EXAMPLE_TOPICS = [
  "Recent advances in sodium-ion batteries for grid energy storage",
  "Current challenges and breakthroughs in green hydrogen electrolysis",
  "Enterprise adoption of small language models vs frontier models in 2025",
  "CRISPR base editing clinical trial progress and safety limitations",
];

interface TopicFormProps {
  displayName: string;
  isSubmitting: boolean;
  apiError: string | null;
  recentSessions: ResearchSessionSummary[];
  historyLoading: boolean;
  onSubmitTopic: (topic: string) => Promise<void>;
}

export function TopicForm({
  displayName,
  isSubmitting,
  apiError,
  recentSessions,
  historyLoading,
  onSubmitTopic,
}: TopicFormProps) {
  const [topic, setTopic] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);

  const submitTopic = async () => {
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

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await submitTopic();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && !isSubmitting) {
      e.preventDefault();
      void submitTopic();
    }
  };

  const displayError = validationError || apiError;

  return (
    <div id="new-research" className="w-full max-w-[1320px] space-y-9 min-w-0">
      {/* Hero welcome header */}
      <div className="space-y-3">
        <div className="inline-flex items-center gap-2 rounded-full border border-indigo-200/80 bg-indigo-50 px-3.5 py-1.5 text-[13px] font-medium text-indigo-700">
          <Sparkles className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate">Welcome back, {displayName}</span>
        </div>
        <h1 className="text-[28px] sm:text-[36px] font-semibold tracking-[-0.03em] leading-[1.15] text-slate-900">
          Research Intelligence Workspace
        </h1>
        <p className="text-[15px] sm:text-[16px] text-slate-600 max-w-2xl leading-relaxed">
          Enter any topic to launch a coordinated three-agent run—web evidence
          retrieval, structured report synthesis, and automated citation review
          with up to two revision passes.
        </p>
      </div>

      {/* Topic submission card */}
      <form
        onSubmit={handleSubmit}
        className="rf-card rounded-2xl p-5 sm:p-7 space-y-5"
      >
        <div className="space-y-2.5">
          <label
            htmlFor="research-topic-input"
            className="block text-[15px] font-semibold text-slate-900"
          >
            What would you like to research?
          </label>
          <textarea
            id="research-topic-input"
            rows={3}
            value={topic}
            onChange={(e) => {
              setTopic(e.target.value);
              if (validationError) setValidationError(null);
            }}
            onKeyDown={handleKeyDown}
            placeholder="e.g. Recent advances in sodium-ion batteries for grid energy storage"
            maxLength={300}
            disabled={isSubmitting}
            className="w-full rounded-xl border border-slate-300 bg-slate-50/40 px-4 py-3 text-[15px] sm:text-[16px] text-slate-900 leading-relaxed placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-3 focus:ring-indigo-500/15 disabled:bg-slate-50 disabled:text-slate-500 transition-colors resize-y"
          />
          <div className="flex flex-wrap items-center justify-between gap-2 text-[13.5px] text-slate-500">
            <span>3 to 300 characters • Saved automatically to your account</span>
            <span className="font-mono text-[13px] text-slate-500 shrink-0 tabular-nums">
              {topic.trim().length}/300
            </span>
          </div>
        </div>

        {displayError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-[14px] text-rose-800"
          >
            <AlertCircle className="h-4.5 w-4.5 shrink-0 mt-0.5 text-rose-600" />
            <span className="break-words">{displayError}</span>
          </div>
        )}

        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pt-1 border-t border-slate-100">
          <div className="flex flex-wrap items-center gap-2.5 text-[13.5px] text-slate-500 pt-2 sm:pt-3">
            <span className="hidden sm:inline text-slate-400">Tip:</span>
            <kbd className="hidden sm:inline-flex items-center rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[12px] text-slate-600">
              Ctrl + Enter
            </kbd>
            <span className="hidden sm:inline text-slate-500">to launch</span>
            <span className="sm:hidden">Three-agent pipeline runs automatically</span>
          </div>

          <button
            type="submit"
            disabled={isSubmitting}
            className="mt-1 sm:mt-3 inline-flex w-full sm:w-auto items-center justify-center gap-2 rounded-xl bg-indigo-600 px-6 py-3 text-[15px] font-semibold text-white shadow-sm hover:bg-indigo-700 focus:outline-none focus:ring-3 focus:ring-indigo-500/30 disabled:cursor-not-allowed disabled:opacity-60 transition-colors"
          >
            {isSubmitting ? (
              <>
                <Loader2 className="h-4.5 w-4.5 animate-spin" />
                Starting Research...
              </>
            ) : (
              <>
                Start Research
                <ArrowRight className="h-4.5 w-4.5" />
              </>
            )}
          </button>
        </div>
      </form>

      {/* How the three-agent pipeline works */}
      <section className="grid grid-cols-1 md:grid-cols-3 gap-3.5" aria-label="Agent pipeline overview">
        <div className="rf-card rounded-2xl p-4 sm:p-5 flex items-start gap-3.5 min-w-0">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-200/80">
            <Search className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h3 className="text-[16px] font-semibold text-slate-900 leading-snug">
              1. Researcher
            </h3>
            <p className="text-[13.5px] text-slate-600 leading-relaxed mt-0.5">
              Retrieves and saves web evidence through Tavily Search.
            </p>
          </div>
        </div>

        <div className="rf-card rounded-2xl p-4 sm:p-5 flex items-start gap-3.5 min-w-0">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-200/80">
            <FilePenLine className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h3 className="text-[16px] font-semibold text-slate-900 leading-snug">
              2. Writer
            </h3>
            <p className="text-[13.5px] text-slate-600 leading-relaxed mt-0.5">
              Synthesizes structured, inline-cited Markdown reports with Gemini.
            </p>
          </div>
        </div>

        <div className="rf-card rounded-2xl p-4 sm:p-5 flex items-start gap-3.5 min-w-0">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-200/80">
            <ClipboardCheck className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <h3 className="text-[16px] font-semibold text-slate-900 leading-snug">
              3. Reviewer
            </h3>
            <p className="text-[13.5px] text-slate-600 leading-relaxed mt-0.5">
              Checks consistency &amp; citations with up to 2 revision loops.
            </p>
          </div>
        </div>
      </section>

      {/* Example topics */}
      <section className="space-y-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-[20px] sm:text-[22px] font-semibold tracking-[-0.02em] text-slate-900">
            Suggested Topics
          </h2>
          <span className="text-[13px] text-slate-500 hidden sm:inline">
            Click any prompt to prefill
          </span>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {EXAMPLE_TOPICS.map((example) => (
            <button
              key={example}
              type="button"
              disabled={isSubmitting}
              onClick={() => {
                setTopic(example);
                setValidationError(null);
              }}
              className="rf-card-interactive group h-full rounded-2xl p-4 sm:p-5 text-left text-[15px] leading-relaxed text-slate-700 hover:text-slate-900 hover:-translate-y-0.5 disabled:opacity-50"
            >
              <div className="flex items-start justify-between gap-3">
                <span className="break-words min-w-0 font-medium">{example}</span>
                <ArrowRight className="h-4.5 w-4.5 shrink-0 mt-0.5 text-slate-300 group-hover:text-indigo-600 group-hover:translate-x-0.5 transition-all" />
              </div>
            </button>
          ))}
        </div>
      </section>

      {/* Recent persistent sessions */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[20px] sm:text-[22px] font-semibold tracking-[-0.02em] text-slate-900">
            Recent Research
          </h2>
          <Link
            href="/history"
            className="text-[14px] font-medium text-indigo-600 hover:text-indigo-700 hover:underline inline-flex items-center gap-1"
          >
            View full history
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        {historyLoading ? (
          <div className="rf-card rounded-2xl p-8 text-[14.5px] text-slate-500 flex items-center justify-center gap-2.5">
            <Loader2 className="h-4.5 w-4.5 animate-spin text-indigo-600" />
            Loading recent sessions...
          </div>
        ) : recentSessions.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white/70 p-10 text-center space-y-2.5">
            <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl bg-slate-100 text-slate-500">
              <FileText className="h-5 w-5" />
            </div>
            <p className="text-[16px] font-semibold text-slate-800">
              No research sessions yet
            </p>
            <p className="text-[14px] text-slate-500 max-w-sm mx-auto">
              Submit a topic above to generate your first evidence-backed report.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-stretch">
            {recentSessions.slice(0, 4).map((item) => {
              const badgeLabel = item.final_status || item.status;
              return (
                <Link
                  key={item.research_id}
                  href={`/research/${item.research_id}`}
                  className="rf-card-interactive group flex h-full min-h-[140px] flex-col justify-between rounded-2xl p-5 text-left min-w-0 hover:-translate-y-0.5"
                >
                  <div className="space-y-2.5 min-w-0">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Badge
                        label={badgeLabel}
                        variant={statusToVariant(badgeLabel)}
                      />
                      <span className="inline-flex items-center gap-1.5 text-[13px] font-medium text-slate-500 shrink-0 tabular-nums">
                        <Clock className="h-3.5 w-3.5 text-slate-400" />
                        {formatShortDateTime(item.created_at)}
                      </span>
                    </div>
                    <h3 className="text-[17px] font-semibold text-slate-900 group-hover:text-indigo-700 transition-colors leading-snug line-clamp-2 break-words">
                      {item.topic}
                    </h3>
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-3 mt-4 border-t border-slate-100 text-[13px]">
                    <span className="font-medium text-slate-600 tabular-nums">
                      {item.review_score !== null &&
                      item.review_score !== undefined ? (
                        <>
                          Review Score:{" "}
                          <strong className="font-semibold text-slate-900">
                            {item.review_score}/10
                          </strong>
                        </>
                      ) : (
                        "Pending review score"
                      )}
                    </span>
                    <span className="inline-flex items-center gap-1 font-medium text-indigo-600 group-hover:translate-x-0.5 transition-transform shrink-0">
                      Open
                      <ArrowRight className="h-3.5 w-3.5" />
                    </span>
                  </div>
                </Link>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
