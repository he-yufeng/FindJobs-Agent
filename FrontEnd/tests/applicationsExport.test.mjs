import assert from "node:assert/strict";
import test from "node:test";

import { applicationsExportCsvUrl } from "../src/lib/applicationsApi.ts";

test("applications export url points at the csv endpoint", () => {
  assert.equal(applicationsExportCsvUrl(), "/api/applications/export.csv");
});
