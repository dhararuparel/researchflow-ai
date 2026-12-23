"use client";

import React from "react";

type BadgeVariant = "neutral" | "blue" | "green" | "amber" | "red";

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  neutral: "bg-slate-100 text-slate-700 border-slate-200/90",
  blue: "bg-indigo-50 text-indigo-700 border-indigo-200/80",
  green: "bg-emerald-50 text-emerald-700 border-emerald-200/80",
  amber: "bg-amber-50 text-amber-800 border-amber-200/90",
  red: "bg-rose-50 text-rose-700 border-rose-200/80",
};

const DOT_CLASSES: Record<BadgeVariant, string> = {
  neutral: "bg-slate-400",
  blue: "bg-indigo-500 animate-pulse",
  green: "bg-emerald-500",
  amber: "bg-amber-500",
  red: "bg-rose-500",
};

export function statusToVariant(status: string | null | undefined): BadgeVariant {
  switch (status) {
    case "APPROVED":
    case "COMPLETED":
    case "completed":
    case "EVIDENCE_SAVED":
      return "green";
    case "running":
    case "queued":
    case "QUEUED":
    case "RESEARCHING":
    case "GENERATING":
    case "REVIEWING":
      return "blue";
    case "NEEDS_REVISION":
    case "REVIEW_FAILED":
    case "INTERRUPTED":
    case "interrupted":
      return "amber";
    case "FAILED":
    case "failed":
    case "CANCELLED":
    case "cancelled":
      return "red";
    default:
      return "neutral";
  }
}

interface BadgeProps {
  label: string;
  variant?: BadgeVariant;
  className?: string;
}

export function Badge({ label, variant = "neutral", className = "" }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[12.5px] font-semibold leading-5 tracking-tight whitespace-nowrap shrink-0 ${VARIANT_CLASSES[variant]} ${className}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full shrink-0 ${DOT_CLASSES[variant]}`} />
      {label}
    </span>
  );
}
