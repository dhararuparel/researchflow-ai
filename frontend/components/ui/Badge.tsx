"use client";

import React from "react";

type BadgeVariant =
  | "neutral"
  | "blue"
  | "green"
  | "amber"
  | "red";

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  neutral: "bg-slate-100 text-slate-700 border-slate-200",
  blue: "bg-blue-50 text-blue-700 border-blue-200",
  green: "bg-emerald-50 text-emerald-700 border-emerald-200",
  amber: "bg-amber-50 text-amber-800 border-amber-200",
  red: "bg-rose-50 text-rose-700 border-rose-200",
};

export function statusToVariant(status: string | null | undefined): BadgeVariant {
  switch (status) {
    case "APPROVED":
    case "completed":
      return "green";
    case "running":
    case "queued":
      return "blue";
    case "NEEDS_REVISION":
      return "amber";
    case "failed":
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
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium tracking-tight ${VARIANT_CLASSES[variant]} ${className}`}
    >
      {label}
    </span>
  );
}
