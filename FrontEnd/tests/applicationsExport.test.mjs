import assert from "node:assert/strict";
import test from "node:test";

import { applicationsExportCsvUrl, applicationsExportIcsUrl } from "../src/lib/applicationsApi.ts";

test("applications export url points at the csv endpoint", () => {
  assert.equal(applicationsExportCsvUrl(), "/api/applications/export.csv");
});

test("applications calendar url points at the ics endpoint", () => {
  assert.equal(applicationsExportIcsUrl(), "/api/applications/calendar.ics");
});
