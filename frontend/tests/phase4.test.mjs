import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const FRONTEND_ROOT = path.resolve(import.meta.dirname, "..");
const REPO_ROOT = path.resolve(FRONTEND_ROOT, "..");

function walkFiles(dir, exts) {
  const results = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.name === "node_modules" || entry.name === ".next" || entry.name === "tests") {
      continue;
    }
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...walkFiles(full, exts));
    } else if (exts.some((ext) => entry.name.endsWith(ext))) {
      results.push(full);
    }
  }
  return results;
}

test("frontend source never exposes service_role key or query-string SSE tokens", () => {
  const files = walkFiles(FRONTEND_ROOT, [".ts", ".tsx", ".js", ".mjs", ".env.example"]);
  assert.ok(files.length > 0);
  for (const filePath of files) {
    const content = fs.readFileSync(filePath, "utf8");
    assert.equal(
      content.includes("SUPABASE_SERVICE_ROLE_KEY"),
      false,
      `Found service role key reference in ${filePath}`
    );
    assert.equal(
      content.includes("new EventSource("),
      false,
      `Native EventSource should be replaced by authenticated fetch SSE in ${filePath}`
    );
  }
});

test("supabase migration enables and forces RLS on all four tables", () => {
  const sqlPath = path.join(REPO_ROOT, "supabase", "migrations", "001_phase4_schema.sql");
  const sql = fs.readFileSync(sqlPath, "utf8");
  for (const table of ["profiles", "research_sessions", "research_results", "research_events"]) {
    assert.ok(sql.includes(`CREATE TABLE IF NOT EXISTS public.${table}`), `Missing table ${table}`);
    assert.ok(
      sql.includes(`ALTER TABLE public.${table} ENABLE ROW LEVEL SECURITY`),
      `Missing RLS enable on ${table}`
    );
    assert.ok(
      sql.includes(`ALTER TABLE public.${table} FORCE ROW LEVEL SECURITY`),
      `Missing FORCE RLS on ${table}`
    );
  }
});

test("deployment configuration files exist and are valid", () => {
  const vercelJson = JSON.parse(
    fs.readFileSync(path.join(FRONTEND_ROOT, "vercel.json"), "utf8")
  );
  assert.equal(vercelJson.framework, "nextjs");

  const renderYaml = fs.readFileSync(path.join(REPO_ROOT, "render.yaml"), "utf8");
  assert.ok(renderYaml.includes("healthCheckPath: /api/health"));
  assert.ok(renderYaml.includes("uvicorn app.api.main:app"));
});
