import assert from 'node:assert/strict';
import test from 'node:test';

import {
  applicationStatusLabel,
  formatApplicationEventTime,
} from '../src/lib/applicationHistory.mts';

test('status labels prefer the known Chinese label and fall back to the raw status', () => {
  assert.equal(applicationStatusLabel('interview'), '面试中');
  assert.equal(applicationStatusLabel('offer'), '已拿 Offer');
  assert.equal(applicationStatusLabel('withdrawn'), 'withdrawn');
});

test('event timestamps keep UTC minutes when the backend saved UTC', () => {
  assert.equal(formatApplicationEventTime('2026-12-21T12:24:41.876924+00:00'), '2026-12-21 12:24 UTC');
  assert.equal(formatApplicationEventTime('2026-12-21T12:24:41Z'), '2026-12-21 12:24 UTC');
  assert.equal(formatApplicationEventTime('2026-12-21 12:24:41'), '2026-12-21 12:24');
});

test('empty or malformed timestamps do not throw', () => {
  assert.equal(formatApplicationEventTime(''), '时间未知');
  assert.equal(formatApplicationEventTime('yesterday'), 'yesterday');
});
