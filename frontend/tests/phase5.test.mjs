import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const FRONTEND_ROOT = path.resolve(import.meta.dirname, "..");
const REPO_ROOT = path.resolve(FRONTEND_ROOT, "..");

function readFrontend(relPath) {
  return fs.readFileSync(path.join(FRONTEND_ROOT, relPath), "utf8");
}

test("Phase 5 SQL migration preserves RLS and grants privileges only to authenticated", () => {
  const sqlPath = path.join(
    REPO_ROOT,
    "supabase",
    "migrations",
    "002_phase5_recovery_and_grants.sql"
  );
  assert.ok(fs.existsSync(sqlPath), "Missing 002_phase5_recovery_and_grants.sql");
  const rawSql = fs.readFileSync(sqlPath, "utf8");
  const nonCommentSql = rawSql
    .split("\n")
    .filter((line) => !line.trim().startsWith("--"))
    .join("\n");

  for (const col of ["stage", "saved_sources", "evidence_saved", "retry_count"]) {
    assert.ok(nonCommentSql.includes(col), `Missing Phase 5 column ${col}`);
  }
  assert.ok(nonCommentSql.includes("'REVIEW_FAILED'"), "Missing REVIEW_FAILED constraint support");
  assert.ok(nonCommentSql.includes("GRANT USAGE ON SCHEMA public TO authenticated"));
  for (const table of ["profiles", "research_sessions", "research_results", "research_events"]) {
    assert.ok(
      nonCommentSql.includes(`ON TABLE public.${table}\n    TO authenticated`),
      `Missing authenticated GRANT for ${table}`
    );
  }

  assert.equal(
    /DISABLE\s+ROW\s+LEVEL\s+SECURITY/i.test(nonCommentSql),
    false,
    "Migration must never disable RLS"
  );
  assert.equal(
    /\bTO\s+(anon|public)\b/i.test(nonCommentSql),
    false,
    "Migration must never grant privileges to anon or public"
  );
});

test("API client exposes authenticated POST retry endpoint", () => {
  const apiTs = readFrontend("lib/api.ts");
  assert.ok(apiTs.includes("export async function retryResearch"));
  assert.ok(apiTs.includes("/retry"));
  assert.ok(apiTs.includes('method: "POST"'));
});

test("AgentPipeline provides recoverable failure UI, Retry Generation guard, and overflow safety", () => {
  const pipeline = readFrontend("components/agents/AgentPipeline.tsx");
  assert.ok(pipeline.includes("Retry Generation"));
  assert.ok(pipeline.includes("disabled={isRetrying || isActive}"));
  assert.ok(pipeline.includes("evidence_saved"));
  assert.ok(pipeline.includes("REVIEW_FAILED"));
  assert.ok(pipeline.includes("min-w-0"));
  assert.ok(pipeline.includes("break-words"));
});

test("Research session page handles retry workflow and SSE event replay continuity", () => {
  const page = readFrontend("app/research/[id]/page.tsx");
  assert.ok(page.includes("retryResearch"));
  assert.ok(page.includes("lastEventIdRef"));
  assert.ok(page.includes("retry_started"));
  assert.ok(page.includes("onRetry={handleRetry}"));
  assert.ok(page.includes("isRetrying={isRetrying}"));
});

test("History page displays recoverable sessions and prevents duplicate retry clicks", () => {
  const history = readFrontend("app/history/page.tsx");
  assert.ok(history.includes("Evidence Saved"));
  assert.ok(history.includes("Retry Generation"));
  assert.ok(history.includes("disabled={Boolean(retryingId)}"));
  assert.ok(history.includes("item.recoverable"));
});

test("AppShell and ReportViewer guard mobile layouts against horizontal overflow and label REVIEW_FAILED honestly", () => {
  const appShell = readFrontend("components/dashboard/AppShell.tsx");
  assert.ok(appShell.includes("overflow-x-hidden"));
  assert.ok(appShell.includes("min-w-0"));

  const reportViewer = readFrontend("components/report/ReportViewer.tsx");
  assert.ok(reportViewer.includes("REVIEW_FAILED"));
  assert.ok(reportViewer.includes("unapproved"));
  assert.ok(reportViewer.includes("overflow-x-auto"));
  assert.ok(reportViewer.includes("break-words"));
});
