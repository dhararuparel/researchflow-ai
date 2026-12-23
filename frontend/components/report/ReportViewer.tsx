"use client";

import React, { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  ExternalLink,
  History,
  Link2,
  ShieldAlert,
} from "lucide-react";
import type { ResearchResultResponse } from "@/lib/types";
import {
  copyTextToClipboard,
  downloadMarkdownFile,
  isSafeHttpUrl,
  slugifyFilename,
} from "@/lib/utils";
import { Badge, statusToVariant } from "@/components/ui/Badge";

interface ReportViewerProps {
  result: ResearchResultResponse;
}

export function ReportViewer({ result }: ReportViewerProps) {
  const [copiedReport, setCopiedReport] = useState(false);
  const [copiedUrl, setCopiedUrl] = useState<string | null>(null);

  const handleCopyReport = async () => {
    const ok = await copyTextToClipboard(result.report);
    if (ok) {
      setCopiedReport(true);
      setTimeout(() => setCopiedReport(false), 2000);
    }
  };

  const handleDownloadReport = () => {
    downloadMarkdownFile(slugifyFilename(result.topic), result.report);
  };

  const handleCopySourceUrl = async (url: string) => {
    const ok = await copyTextToClipboard(url);
    if (ok) {
      setCopiedUrl(url);
      setTimeout(() => setCopiedUrl(null), 1800);
    }
  };

  const isApproved = result.final_status === "APPROVED" && result.approved;

  return (
    <div className="space-y-6 min-w-0">
      {/* Status & Actions Header */}
      <div className="rf-card rounded-2xl p-5 sm:p-6 space-y-4">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="space-y-2 min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <Badge
                label={result.final_status}
                variant={statusToVariant(result.final_status)}
              />
              {(result.retry_count ?? 0) > 0 && (
                <span className="inline-flex items-center rounded-full border border-indigo-200/80 bg-indigo-50 px-2.5 py-0.5 text-[12.5px] font-semibold text-indigo-700">
                  Retries: {result.retry_count}
                </span>
              )}
            </div>
            <h2 className="text-[22px] sm:text-[26px] font-semibold tracking-[-0.025em] leading-snug text-slate-900 break-words">
              {result.topic}
            </h2>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 w-full md:w-auto shrink-0">
            <button
              type="button"
              onClick={handleCopyReport}
              className="flex-1 md:flex-initial inline-flex items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-[14px] font-semibold text-slate-700 hover:border-slate-300 hover:bg-slate-50 transition-colors"
            >
              {copiedReport ? (
                <>
                  <Check className="h-4 w-4 text-emerald-600" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="h-4 w-4" />
                  Copy Report
                </>
              )}
            </button>
            <button
              type="button"
              onClick={handleDownloadReport}
              className="flex-1 md:flex-initial inline-flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-[14px] font-semibold text-white shadow-xs hover:bg-slate-800 transition-colors"
            >
              <Download className="h-4 w-4" />
              Download .md
            </button>
          </div>
        </div>

        {/* Compact report metrics summary */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-1">
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3.5 py-2.5">
            <div className="text-[12.5px] font-medium text-slate-500">Review Score</div>
            <div className="text-[18px] font-semibold text-slate-900 tabular-nums mt-0.5">
              {result.latest_score !== null ? `${result.latest_score}/10` : "—"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3.5 py-2.5">
            <div className="text-[12.5px] font-medium text-slate-500">Sources</div>
            <div className="text-[18px] font-semibold text-slate-900 tabular-nums mt-0.5">
              {result.sources.length}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3.5 py-2.5">
            <div className="text-[12.5px] font-medium text-slate-500">Citation Coverage</div>
            <div className="text-[18px] font-semibold text-slate-900 tabular-nums mt-0.5">
              {result.source_validation
                ? `${result.source_validation.citation_coverage_percent}%`
                : "—"}
            </div>
          </div>
          <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3.5 py-2.5">
            <div className="text-[12.5px] font-medium text-slate-500">Revisions</div>
            <div className="text-[18px] font-semibold text-slate-900 tabular-nums mt-0.5">
              {result.revision_count}/{result.max_revisions}
            </div>
          </div>
        </div>

        {!isApproved && (
          <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-[14px] text-amber-900 leading-relaxed">
            <AlertTriangle className="h-4.5 w-4.5 shrink-0 mt-0.5 text-amber-700" />
            <span className="break-words">
              {result.final_status === "REVIEW_FAILED" ? (
                <>
                  Final status is <strong>REVIEW_FAILED</strong>. Reviewer
                  evaluation could not complete after bounded retries, so this
                  preserved Writer report is <strong>unapproved</strong>. You
                  can retry generation above using the saved Tavily evidence.
                </>
              ) : (
                <>
                  Final status is <strong>{result.final_status}</strong>. The
                  Reviewer did not approve this report within the maximum{" "}
                  {result.max_revisions} revision attempt(s). Review the
                  feedback and sources carefully before relying on it.
                </>
              )}
            </span>
          </div>
        )}
      </div>

      {/* Main layout: Markdown Report + Right Rail (Sources, Citation Check, Review History) */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6 items-start">
        {/* Rendered Markdown Report */}
        <article className="xl:col-span-2 min-w-0 rf-card rounded-2xl p-5 sm:p-10">
          <div className="markdown-report overflow-x-auto break-words max-w-none">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                a: ({ href, children }) => {
                  if (!isSafeHttpUrl(href)) {
                    return <span className="text-slate-700">{children}</span>;
                  }
                  return (
                    <a
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="break-words"
                    >
                      {children}
                    </a>
                  );
                },
              }}
            >
              {result.report}
            </ReactMarkdown>
          </div>
        </article>

        {/* Side Column */}
        <div className="space-y-5 min-w-0">
          {/* Deterministic Citation Validation & Scope Notice */}
          <section className="rf-card rounded-2xl p-5 sm:p-6 space-y-4 min-w-0">
            <div className="flex items-center gap-2.5 text-[17px] font-semibold text-slate-900">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-700">
                <ShieldAlert className="h-4 w-4" />
              </div>
              Verification &amp; Citations
            </div>

            {result.source_validation ? (
              <div className="space-y-2.5 text-[14px] text-slate-700">
                <div className="flex justify-between gap-3">
                  <span className="text-slate-500">Valid source URLs</span>
                  <span className="font-semibold text-slate-900 shrink-0 tabular-nums">
                    {result.source_validation.source_validation.valid_urls.length}/
                    {result.source_validation.source_validation.total_sources}
                  </span>
                </div>
                <div className="flex justify-between gap-3">
                  <span className="text-slate-500">Citation coverage</span>
                  <span className="font-semibold text-slate-900 shrink-0 tabular-nums">
                    {result.source_validation.citation_coverage_percent}%
                  </span>
                </div>
                <div className="flex justify-between gap-3">
                  <span className="text-slate-500">Unmatched URLs</span>
                  <span className="font-semibold text-slate-900 shrink-0 tabular-nums">
                    {result.source_validation.unmatched_report_urls.length}
                  </span>
                </div>
                <div className="flex justify-between gap-3">
                  <span className="text-slate-500">References section</span>
                  <span className="font-semibold text-slate-900 shrink-0">
                    {result.source_validation.has_references_section
                      ? "Present"
                      : "Missing"}
                  </span>
                </div>
              </div>
            ) : (
              <p className="text-[14px] text-slate-500">
                No citation validation data available.
              </p>
            )}

            <div className="rounded-xl bg-slate-50 border border-slate-200/80 p-3.5 text-[13px] leading-relaxed text-slate-600">
              <strong className="text-slate-800">Verification scope:</strong> URL checks
              validate syntax and match links against retrieved Tavily results; LLM review
              evaluates consistency with search snippets. Independent webpage fetching is
              not performed.
            </div>
          </section>

          {/* Retrieved Sources */}
          <section className="rf-card rounded-2xl p-5 sm:p-6 space-y-4 min-w-0">
            <div className="flex items-center gap-2.5 text-[17px] font-semibold text-slate-900">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-sky-50 text-sky-700">
                <Link2 className="h-4 w-4" />
              </div>
              Retrieved Sources ({result.sources.length})
            </div>

            {result.sources.length === 0 ? (
              <p className="text-[14px] text-slate-500">
                No web sources were retrieved for this topic.
              </p>
            ) : (
              <ul className="space-y-3">
                {result.sources.map((source, idx) => (
                  <li
                    key={`${source.url}-${idx}`}
                    className="rounded-xl border border-slate-200/85 bg-slate-50/40 p-3.5 space-y-2"
                  >
                    <div className="flex items-start justify-between gap-2 min-w-0">
                      <div className="text-[14px] font-semibold text-slate-900 leading-snug min-w-0 break-words">
                        {source.title || "Untitled Source"}
                      </div>
                      <span className="shrink-0 rounded-md bg-white border border-slate-200 px-2 py-0.5 font-mono text-[12.5px] text-slate-600 tabular-nums">
                        {source.score.toFixed(2)}
                      </span>
                    </div>
                    <p className="text-[13.5px] text-slate-600 leading-relaxed line-clamp-3 break-words">
                      {source.content}
                    </p>
                    {isSafeHttpUrl(source.url) && (
                      <div className="flex items-center justify-between gap-2 pt-1 min-w-0">
                        <a
                          href={source.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1.5 text-[13.5px] font-medium text-indigo-600 hover:underline min-w-0 flex-1"
                        >
                          <ExternalLink className="h-3.5 w-3.5 shrink-0" />
                          <span className="truncate">{source.url}</span>
                        </a>
                        <button
                          type="button"
                          onClick={() => handleCopySourceUrl(source.url)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[12.5px] font-medium text-slate-700 hover:bg-slate-100 transition-colors shrink-0"
                        >
                          {copiedUrl === source.url ? (
                            <>
                              <Check className="h-3 w-3 text-emerald-600" />
                              Copied
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" />
                              Copy
                            </>
                          )}
                        </button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Review & Revision History */}
          <section className="rf-card rounded-2xl p-5 sm:p-6 space-y-4 min-w-0">
            <div className="flex items-center gap-2.5 text-[17px] font-semibold text-slate-900">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                <History className="h-4 w-4" />
              </div>
              Review History ({result.review_history.length})
            </div>

            {result.review_history.length === 0 ? (
              <p className="text-[14px] text-slate-500">No review rounds logged.</p>
            ) : (
              <div className="space-y-3">
                {result.review_history.map((entry, idx) => (
                  <div
                    key={`${entry.revision_number}-${idx}`}
                    className="rounded-xl border border-slate-200/85 bg-slate-50/40 p-4 space-y-2.5 text-[13.5px]"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900">
                        {entry.revision_number === 0
                          ? "Initial Review"
                          : `Revision #${entry.revision_number}`}
                      </span>
                      <div className="flex items-center gap-2 shrink-0">
                        <span className="font-mono text-[13px] font-semibold text-slate-700 tabular-nums">
                          {entry.score}/10
                        </span>
                        <Badge
                          label={entry.decision}
                          variant={statusToVariant(entry.decision)}
                        />
                      </div>
                    </div>

                    {entry.revision_feedback && (
                      <p className="text-slate-700 leading-relaxed break-words">
                        {entry.revision_feedback}
                      </p>
                    )}

                    {entry.weaknesses.length > 0 && (
                      <div>
                        <div className="font-semibold text-slate-800 mb-1">
                          Weaknesses
                        </div>
                        <ul className="list-disc pl-4 text-slate-600 space-y-1 break-words">
                          {entry.weaknesses.map((w, wIdx) => (
                            <li key={wIdx}>{w}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {entry.strengths.length > 0 && (
                      <div>
                        <div className="font-semibold text-slate-800 mb-1">
                          Strengths
                        </div>
                        <ul className="list-disc pl-4 text-slate-600 space-y-1 break-words">
                          {entry.strengths.map((s, sIdx) => (
                            <li key={sIdx}>{s}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
