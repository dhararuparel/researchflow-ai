"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/auth/AuthContext";
import { AppShell } from "@/components/dashboard/AppShell";
import { TopicForm } from "@/components/research/TopicForm";
import { fetchResearchHistory, startResearch } from "@/lib/api";
import type { ResearchSessionSummary } from "@/lib/types";

export function ResearchDashboard() {
  const router = useRouter();
  const { user, profile, accessToken, getAccessToken } = useAuth();
  const [recentSessions, setRecentSessions] = useState<ResearchSessionSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  useEffect(() => {
    if (!accessToken) {
      setHistoryLoading(false);
      return;
    }

    let cancelled = false;
    setHistoryLoading(true);
    fetchResearchHistory(accessToken, { limit: 4, offset: 0 })
      .then((res) => {
        if (!cancelled) setRecentSessions(res.items);
      })
      .catch(() => {
        // Non-blocking on initial dashboard render.
      })
      .finally(() => {
        if (!cancelled) setHistoryLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [accessToken]);

  const handleSubmitTopic = async (topic: string) => {
    setIsSubmitting(true);
    setSubmitError(null);
    try {
      const token = await getAccessToken();
      if (!token) {
        router.push("/login");
        return;
      }
      const created = await startResearch(token, topic);
      router.push(`/research/${created.research_id}`);
    } catch (err) {
      setSubmitError(
        err instanceof Error ? err.message : "Failed to start research job."
      );
      setIsSubmitting(false);
    }
  };

  const displayName =
    profile?.display_name ||
    (typeof user?.user_metadata?.display_name === "string"
      ? user.user_metadata.display_name
      : null) ||
    user?.email?.split("@")[0] ||
    "Researcher";

  return (
    <AppShell breadcrumb="Dashboard">
      <TopicForm
        displayName={displayName}
        isSubmitting={isSubmitting}
        apiError={submitError}
        recentSessions={recentSessions}
        historyLoading={historyLoading}
        onSubmitTopic={handleSubmitTopic}
      />
    </AppShell>
  );
}
