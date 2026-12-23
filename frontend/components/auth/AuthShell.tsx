"use client";

import React from "react";
import { FlaskConical, AlertTriangle } from "lucide-react";
import { isSupabaseClientConfigured } from "@/lib/supabase/client";

interface AuthShellProps {
  title: string;
  subtitle: string;
  children: React.ReactNode;
}

export function AuthShell({ title, subtitle, children }: AuthShellProps) {
  const configured = isSupabaseClientConfigured();

  return (
    <div className="min-h-dvh flex flex-col items-center justify-center rf-canvas px-4 py-12">
      <div className="w-full max-w-[440px] space-y-6">
        <div className="flex flex-col items-center text-center space-y-2.5">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-900 text-white shadow-sm">
            <FlaskConical className="h-6 w-6" />
          </div>
          <h1 className="text-[26px] sm:text-[30px] font-semibold tracking-[-0.025em] text-slate-900 leading-tight">
            {title}
          </h1>
          <p className="text-[15px] text-slate-600 max-w-sm leading-relaxed">
            {subtitle}
          </p>
        </div>

        {!configured && (
          <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-[13px] text-amber-900">
            <AlertTriangle className="h-4.5 w-4.5 shrink-0 mt-0.5 text-amber-700" />
            <div>
              Supabase environment variables are not configured in{" "}
              <code className="font-mono text-xs">frontend/.env.local</code>. Set{" "}
              <code className="font-mono text-xs">NEXT_PUBLIC_SUPABASE_URL</code> and{" "}
              <code className="font-mono text-xs">NEXT_PUBLIC_SUPABASE_ANON_KEY</code>{" "}
              to enable authentication.
            </div>
          </div>
        )}

        <div className="rf-card rounded-2xl p-6 sm:p-7">{children}</div>
      </div>
    </div>
  );
}
