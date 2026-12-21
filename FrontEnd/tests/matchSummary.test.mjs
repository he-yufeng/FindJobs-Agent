import assert from "node:assert/strict";
import test from "node:test";

import { buildMatchViews, skillRelation } from "../src/lib/matchSummary.mts";

const matches = [
  {
    job_id: "backend",
    match_score: 82,
    matched_skills: ["Python", "SQL"],
    missing_skills: ["Kubernetes", "Go"],
  },
  {
    job_id: "frontend",
    match_score: 45,
    matched_skills: ["TypeScript"],
  },
];

test("buildMatchViews indexes scores and copies matched and missing skills", () => {
  const views = buildMatchViews(matches);
  assert.deepEqual(views.backend, {
    score: 82,
    matched: ["Python", "SQL"],
    missing: ["Kubernetes", "Go"],
  });
  assert.deepEqual(views.frontend, {
    score: 45,
    matched: ["TypeScript"],
    missing: [],
  });
  assert.notEqual(views.backend.matched, matches[0].matched_skills);
  assert.deepEqual(buildMatchViews([]), {});
});

test("skillRelation classifies matched, missing and unknown skills case-insensitively", () => {
  const view = buildMatchViews(matches).backend;
  assert.equal(skillRelation(" python ", view), "matched");
  assert.equal(skillRelation("KUBERNETES", view), "missing");
  assert.equal(skillRelation("Docker", view), "unknown");
  assert.equal(skillRelation("", view), "unknown");
  assert.equal(skillRelation("Python", undefined), "unknown");
});
