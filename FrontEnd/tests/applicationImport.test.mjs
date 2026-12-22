import assert from "node:assert/strict";
import test from "node:test";

import { formatApplicationImportSummary } from "../src/lib/applicationImport.mts";
import { importApplicationsCsv } from "../src/lib/applicationsApi.ts";

test("formats import counts and omits unchanged when zero", () => {
  assert.equal(
    formatApplicationImportSummary({ rows: 3, imported: 2, created: 1, updated: 1, unchanged: 0 }),
    "已导入 2 条投递（新增 1，更新 1）",
  );
  assert.equal(
    formatApplicationImportSummary({ rows: 3, imported: 0, created: 0, updated: 0, unchanged: 3 }),
    "已导入 0 条投递（新增 0，更新 0，未变化 3）",
  );
  assert.equal(
    formatApplicationImportSummary({ rows: 0, imported: 0, created: 0, updated: 0, unchanged: 0 }),
    "CSV 没有可导入的投递记录",
  );
});

test("importApplicationsCsv posts the file as multipart and returns counts", async () => {
  const calls = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    return new Response(
      JSON.stringify({ success: true, rows: 1, imported: 1, created: 1, updated: 0, unchanged: 0 }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  };
  try {
    const file = new File(["job_id,status\nj1,applied\n"], "applications.csv", { type: "text/csv" });
    const result = await importApplicationsCsv(file);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "/api/applications/import.csv");
    assert.equal(calls[0].init.method, "POST");
    assert.ok(calls[0].init.body instanceof FormData);
    assert.equal(calls[0].init.body.get("file").name, "applications.csv");
    assert.equal(result.created, 1);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("importApplicationsCsv surfaces server validation errors", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response(
    JSON.stringify({
      success: false,
      error: "invalid applications CSV (row 2: unknown status 'ghosted')",
    }),
    { status: 400, headers: { "Content-Type": "application/json" } },
  );
  try {
    const file = new File(["job_id,status\nj1,ghosted\n"], "applications.csv", { type: "text/csv" });
    await assert.rejects(() => importApplicationsCsv(file), /unknown status 'ghosted'/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
