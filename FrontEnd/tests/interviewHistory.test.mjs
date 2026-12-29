import assert from 'node:assert/strict';
import test from 'node:test';

import {
  buildTranscriptExport,
  countQuestionsInMessages,
  formatAverageScore,
  formatInterviewTime,
  interviewStatusLabel,
  isInterviewCompleted,
  selectSessionsForJob,
} from '../src/lib/interviewHistory.mts';

const session = (id, jobId, startedAt, extra = {}) => ({
  id,
  resume_id: 'r1',
  job_id: jobId,
  started_at: startedAt,
  status: 'active',
  ...extra,
});

test('history filters by job, sorts newest first, and leaves the input untouched', () => {
  const sessions = [
    session('old', 'job-a', '2026-12-20T09:00:00'),
    session('other', 'job-b', '2026-12-26T12:00:00'),
    session('new', 'job-a', '2026-12-27T08:30:00+00:00'),
    session('no-job', undefined, '2026-12-25T12:00:00'),
  ];
  const originalOrder = sessions.map((item) => item.id);

  const selected = selectSessionsForJob(sessions, 'job-a');

  assert.deepEqual(selected.map((item) => item.id), ['new', 'old']);
  assert.deepEqual(sessions.map((item) => item.id), originalOrder);
});

test('legacy active sessions with a summary stage count as completed', () => {
  assert.equal(isInterviewCompleted({ status: 'completed' }), true);
  assert.equal(isInterviewCompleted({ status: 'active', stage: 'summary' }), true);
  assert.equal(isInterviewCompleted({ status: 'active', stage: 'qa' }), false);
  assert.equal(interviewStatusLabel({ status: 'active', stage: 'greeting' }), '进行中');
  assert.equal(interviewStatusLabel({ status: 'completed' }), '已完成');
});

test('interview timestamps use the shared formatter', () => {
  assert.equal(formatInterviewTime('2026-12-27T08:30:12'), '2026-12-27 08:30');
  assert.equal(formatInterviewTime('2026-12-27T08:30:12+00:00'), '2026-12-27 08:30 UTC');
  assert.equal(formatInterviewTime(''), '时间未知');
});

test('question count reads the highest asked question from assistant messages', () => {
  const messages = [
    { id: 'm1', session_id: 's1', role: 'assistant', content: '先做个自我介绍', created_at: '' },
    { id: 'm2', session_id: 's1', role: 'user', content: 'Question 9: not from assistant', created_at: '' },
    { id: 'm3', session_id: 's1', role: 'assistant', content: 'Question 1:\n什么是 GIL？', created_at: '' },
    { id: 'm4', session_id: 's1', role: 'assistant', content: 'Question 2:\n解释一下锁。', created_at: '' },
  ];

  assert.equal(countQuestionsInMessages(messages), 2);
  assert.equal(countQuestionsInMessages([]), 0);
});

test('transcript export includes the session date, role labels, and safe filename', () => {
  const messages = [
    { id: 'm1', session_id: 's1', role: 'assistant', content: '请自我介绍', created_at: '' },
    { id: 'm2', session_id: 's1', role: 'user', content: '我是 Ada', created_at: '' },
  ];
  const exported = buildTranscriptExport(
    messages,
    { title: 'AI/ML Engineer', company: 'Example Co' },
    '2026-12-27T08:30:12',
  );

  assert.match(exported.content, /岗位：AI\/ML Engineer - Example Co/);
  assert.match(exported.content, /日期：2026-12-27/);
  assert.match(exported.content, /\[AI面试官\]\n请自我介绍/);
  assert.match(exported.content, /\[我\]\n我是 Ada/);
  assert.equal(exported.filename, '面试记录_AI_ML Engineer_2026-12-27.txt');
});

test('average score formatting keeps one decimal and hides missing legacy scores', () => {
  assert.equal(formatAverageScore(4), '4.0');
  assert.equal(formatAverageScore(3.666), '3.7');
  assert.equal(formatAverageScore(null), null);
  assert.equal(formatAverageScore(undefined), null);
  assert.equal(formatAverageScore(Number.NaN), null);
});

test('transcript export includes the persisted average score only when present', () => {
  const messages = [
    { id: 'm1', session_id: 's1', role: 'assistant', content: '请自我介绍', created_at: '' },
  ];
  const withScore = buildTranscriptExport(
    messages,
    { title: 'Backend Engineer', company: 'Acme' },
    '2026-12-27T08:30:12',
    4.25,
  );
  const withoutScore = buildTranscriptExport(
    messages,
    { title: 'Backend Engineer', company: 'Acme' },
    '2026-12-27T08:30:12',
  );

  assert.match(withScore.content, /日期：2026-12-27\n平均得分：4\.3\/5\n/);
  assert.doesNotMatch(withoutScore.content, /平均得分/);
});
