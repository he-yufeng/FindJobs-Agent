import type { InterviewMessage, InterviewSession } from '../types';
import { formatApplicationEventTime } from './applicationHistory.mts';

export interface TranscriptJob {
  title: string;
  company: string;
}

export interface TranscriptExport {
  content: string;
  filename: string;
}

export const formatInterviewTime = formatApplicationEventTime;

function sessionTime(session: InterviewSession): number {
  const parsed = Date.parse(session.started_at);
  return Number.isNaN(parsed) ? 0 : parsed;
}

export function selectSessionsForJob(
  sessions: InterviewSession[],
  jobId: string,
): InterviewSession[] {
  return sessions
    .filter((session) => session.job_id === jobId)
    .sort(
      (a, b) =>
        sessionTime(b) - sessionTime(a) ||
        b.started_at.localeCompare(a.started_at) ||
        a.id.localeCompare(b.id),
    );
}

export function isInterviewCompleted(
  session: Pick<InterviewSession, 'status' | 'stage'>,
): boolean {
  return session.status === 'completed' || session.stage === 'summary';
}

export function interviewStatusLabel(
  session: Pick<InterviewSession, 'status' | 'stage'>,
): string {
  return isInterviewCompleted(session) ? '已完成' : '进行中';
}

export function countQuestionsInMessages(messages: InterviewMessage[]): number {
  let highest = 0;
  for (const message of messages) {
    if (message.role !== 'assistant') continue;
    for (const match of message.content.matchAll(/Question\s+(\d+):/g)) {
      const number = Number(match[1]);
      if (Number.isFinite(number)) highest = Math.max(highest, number);
    }
  }
  return highest;
}

export function buildTranscriptExport(
  messages: InterviewMessage[],
  job: TranscriptJob,
  startedAt: string,
): TranscriptExport {
  const dateMatch = /^(\d{4}-\d{2}-\d{2})/.exec(startedAt);
  const date = dateMatch ? dateMatch[1] : '未知日期';
  const text = messages
    .map((message) => `[${message.role === 'user' ? '我' : 'AI面试官'}]\n${message.content}`)
    .join('\n\n---\n\n');
  const header = `FindBestCareers 面试记录\n岗位：${job.title} - ${job.company}\n日期：${date}\n\n${'='.repeat(50)}\n\n`;
  const safeTitle = job.title.replace(/[\\/:*?"<>|]+/g, '_').trim() || 'interview';
  return {
    content: header + text,
    filename: `面试记录_${safeTitle}_${date}.txt`,
  };
}
