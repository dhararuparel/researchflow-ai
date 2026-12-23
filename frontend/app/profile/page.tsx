"use client";

import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  Calendar,
  Check,
  CheckCircle2,
  Copy,
  Fingerprint,
  Loader2,
  Lock,
  Mail,
} from "lucide-react";
import { useAuth } from "@/components/auth/AuthContext";
import { AppShell } from "@/components/dashboard/AppShell";
import { ApiError, updateProfile } from "@/lib/api";
import { copyTextToClipboard, formatShortDateTime } from "@/lib/utils";

export default function ProfilePage() {
  const { user, profile, getAccessToken, refreshProfile } = useAuth();
  const [displayName, setDisplayName] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState(false);

  useEffect(() => {
    if (profile?.display_name) {
      setDisplayName(profile.display_name);
    } else if (typeof user?.user_metadata?.display_name === "string") {
      setDisplayName(user.user_metadata.display_name);
    }
  }, [profile, user]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSaved(false);
    const cleaned = displayName.trim();
    if (!cleaned) {
      setError("Display name cannot be empty.");
      return;
    }

    setSaving(true);
    try {
      const token = await getAccessToken();
      if (!token) {
        setError("Session expired. Please sign in again.");
        return;
      }
      await updateProfile(token, cleaned);
      await refreshProfile();
      setSaved(true);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to update profile."
      );
    } finally {
      setSaving(false);
    }
  };

  const handleCopyUserId = async () => {
    if (!user?.id) return;
    const ok = await copyTextToClipboard(user.id);
    if (ok) {
      setCopiedId(true);
      setTimeout(() => setCopiedId(false), 1800);
    }
  };

  const resolvedName =
    displayName.trim() ||
    profile?.display_name ||
    user?.email?.split("@")[0] ||
    "Researcher";
  const initials = resolvedName.slice(0, 1).toUpperCase();
  const createdAt = profile?.created_at || user?.created_at || null;
  const updatedAt = profile?.updated_at || null;

  return (
    <AppShell breadcrumb="Profile" backHref="/" backLabel="Dashboard">
      <div className="mx-auto w-full max-w-[960px] space-y-7 min-w-0">
        {/* Page Heading */}
        <div className="space-y-2">
          <h1 className="text-[30px] sm:text-[34px] font-semibold tracking-[-0.03em] leading-tight text-slate-900">
            User Profile
          </h1>
          <p className="text-[15.5px] text-slate-600 leading-relaxed">
            Review your account details and update how your name appears across
            ResearchFlow AI.
          </p>
        </div>

        {/* Balanced Two-Column Layout */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Account Information Card */}
          <section className="lg:col-span-5 rf-card rounded-2xl p-6 sm:p-7 space-y-6 min-w-0">
            <div className="flex items-center gap-4 min-w-0">
              <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-200/80 text-2xl font-semibold shadow-xs">
                {initials}
              </div>
              <div className="min-w-0 space-y-1.5">
                <h2 className="text-[20px] font-semibold tracking-[-0.02em] text-slate-900 truncate">
                  {resolvedName}
                </h2>
                <span className="inline-flex items-center rounded-full border border-indigo-200/60 bg-indigo-50/70 px-2.5 py-0.5 text-[12.5px] font-medium text-indigo-700">
                  Account
                </span>
              </div>
            </div>

            <div className="border-t border-slate-100 pt-5 space-y-4">
              <h3 className="text-[13px] font-semibold uppercase tracking-wider text-slate-500">
                Account Overview
              </h3>

              <div className="space-y-3.5">
                {createdAt && (
                  <div className="flex items-start gap-3 min-w-0">
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-slate-50 border border-slate-200/80 text-slate-500">
                      <Calendar className="h-4 w-4" />
                    </div>
                    <div className="min-w-0">
                      <div className="text-[13px] font-medium text-slate-500">
                        Member since
                      </div>
                      <div className="text-[14.5px] font-medium text-slate-900">
                        {formatShortDateTime(createdAt)}
                      </div>
                    </div>
                  </div>
                )}

                <div className="flex items-start gap-3 min-w-0">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-slate-50 border border-slate-200/80 text-slate-500">
                    <Mail className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium text-slate-500">
                      Primary email
                    </div>
                    <div className="text-[14.5px] font-medium text-slate-900 break-all">
                      {user?.email || "—"}
                    </div>
                  </div>
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 px-3.5 py-3 flex items-start gap-2.5 text-[13px] text-slate-600">
              <Lock className="h-4 w-4 shrink-0 mt-0.5 text-slate-400" />
              <span className="leading-snug">
                Your email address and User ID are managed by Supabase
                Authentication.
              </span>
            </div>
          </section>

          {/* Editable Profile Form Card */}
          <form
            onSubmit={handleSave}
            className="lg:col-span-7 rf-card rounded-2xl p-6 sm:p-7 space-y-6 min-w-0"
          >
            <div className="space-y-1 border-b border-slate-100 pb-5">
              <h2 className="text-[20px] font-semibold tracking-[-0.02em] text-slate-900">
                Profile Details
              </h2>
              <p className="text-[14.5px] text-slate-600">
                Update your display name for your workspace greeting and sidebar.
              </p>
            </div>

            {error && (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-[14px] text-rose-800"
              >
                <AlertCircle className="h-4.5 w-4.5 shrink-0 mt-0.5 text-rose-600" />
                <span className="break-words">{error}</span>
              </div>
            )}

            {saved && (
              <div className="flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-[14px] text-emerald-900">
                <CheckCircle2 className="h-4.5 w-4.5 shrink-0 mt-0.5 text-emerald-600" />
                <span>Profile updated successfully.</span>
              </div>
            )}

            <div className="space-y-5">
              <div className="space-y-2">
                <label
                  htmlFor="profile-display-name"
                  className="block text-[14.5px] font-semibold text-slate-800"
                >
                  Display name
                </label>
                <input
                  id="profile-display-name"
                  type="text"
                  required
                  maxLength={80}
                  value={displayName}
                  onChange={(e) => {
                    setDisplayName(e.target.value);
                    if (saved) setSaved(false);
                  }}
                  placeholder="Enter your display name"
                  className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-[15.5px] text-slate-900 placeholder:text-slate-400 hover:border-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-3 focus:ring-indigo-500/15 transition-colors"
                />
                <div className="flex flex-wrap items-center justify-between gap-2 text-[13px] text-slate-500">
                  <span>Shown in your sidebar and dashboard welcome banner.</span>
                  <span className="font-mono text-[12.5px] tabular-nums shrink-0">
                    {displayName.trim().length}/80
                  </span>
                </div>
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="profile-email"
                  className="block text-[14px] font-medium text-slate-700"
                >
                  Email address
                </label>
                <input
                  id="profile-email"
                  type="email"
                  readOnly
                  value={user?.email || ""}
                  className="w-full rounded-xl border border-slate-200 bg-slate-50/90 px-4 py-2.5 text-[15px] text-slate-600 cursor-default"
                />
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <label
                    htmlFor="profile-user-id"
                    className="flex items-center gap-1.5 text-[14px] font-medium text-slate-700"
                  >
                    <Fingerprint className="h-4 w-4 text-slate-400" />
                    User ID
                  </label>
                  {user?.id && (
                    <button
                      type="button"
                      onClick={() => void handleCopyUserId()}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[12.5px] font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900 transition-colors shrink-0"
                    >
                      {copiedId ? (
                        <>
                          <Check className="h-3 w-3 text-emerald-600" />
                          Copied
                        </>
                      ) : (
                        <>
                          <Copy className="h-3 w-3" />
                          Copy ID
                        </>
                      )}
                    </button>
                  )}
                </div>
                <input
                  id="profile-user-id"
                  type="text"
                  readOnly
                  value={user?.id || ""}
                  className="w-full rounded-xl border border-slate-200 bg-slate-50/90 px-4 py-2.5 font-mono text-[13.5px] text-slate-600 cursor-default"
                />
              </div>
            </div>

            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pt-5 border-t border-slate-100">
              <span className="text-[13px] text-slate-500">
                {updatedAt
                  ? `Last updated ${formatShortDateTime(updatedAt)}`
                  : "Changes apply immediately across your account."}
              </span>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex w-full sm:w-auto items-center justify-center gap-2 rounded-xl bg-indigo-600 px-6 py-3 text-[15px] font-semibold text-white shadow-sm hover:bg-indigo-700 focus:outline-none focus:ring-3 focus:ring-indigo-500/30 disabled:opacity-60 transition-colors shrink-0"
              >
                {saving ? (
                  <>
                    <Loader2 className="h-4.5 w-4.5 animate-spin" />
                    Saving...
                  </>
                ) : (
                  "Save Profile"
                )}
              </button>
            </div>
          </form>
        </div>
      </div>
    </AppShell>
  );
}
