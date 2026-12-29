import type { InterviewMessage, InterviewSession, JobMatch, JobPosition, Resume, ResumeSkill, TopSkillGap } from '../types';

const API_BASE = (import.meta.env.VITE_API_URL || '/api').replace(/\/$/, '');

type UploadResumeResponse = {
  resume: Resume;
  skills: ResumeSkill[];
};

type JobsResponse = {
  jobs: JobPosition[];
};

type JobMatchResponse = {
  matches: JobMatch[];
  top_skill_gaps?: TopSkillGap[];
};

export interface JobMatchReport {
  matches: JobMatch[];
  top_skill_gaps: TopSkillGap[];
}

type StartInterviewResponse = {
  session_id: string;
  message: string;
};

type InterviewMessageResponse = {
  message: string;
  stage?: string;
  status?: 'active' | 'completed';
  qa_count?: number;
  average_score?: number | null;
  final_feedback?: string | null;
};

export interface InterviewChatResponse {
  message: string;
  stage: string;
  status: 'active' | 'completed';
  qa_count: number;
  average_score?: number | null;
  final_feedback?: string | null;
}

type InterviewListResponse = {
  sessions: InterviewSession[];
};

export interface InterviewSessionDetail {
  session: InterviewSession;
  messages: InterviewMessage[];
}

type HealthResponse = {
  status: string;
  demo?: boolean;
};

export async function getHealth(): Promise<HealthResponse> {
  const response = await fetch(`${API_BASE}/health`);
  return readJson<HealthResponse>(response);
}

async function readJson<T>(response: Response): Promise<T> {
  const text = await response.text();
  const body = text ? JSON.parse(text) : {};

  if (!response.ok) {
    const message =
      typeof body?.error === 'string'
        ? body.error
        : typeof body?.message === 'string'
          ? body.message
          : `Request failed with ${response.status}`;
    throw new Error(message);
  }

  return body as T;
}

export async function simulateResumeUpload(file: File): Promise<UploadResumeResponse> {
  const form = new FormData();
  form.append('file', file);

  const response = await fetch(`${API_BASE}/resume/upload`, {
    method: 'POST',
    body: form,
  });

  return readJson<UploadResumeResponse>(response);
}

export async function getJobs(): Promise<JobPosition[]> {
  const response = await fetch(`${API_BASE}/jobs`);
  const data = await readJson<JobsResponse>(response);
  return data.jobs;
}

export async function getJobMatchReport(resumeId: string): Promise<JobMatchReport> {
  const response = await fetch(`${API_BASE}/jobs/match`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ resume_id: resumeId }),
  });
  const data = await readJson<JobMatchResponse>(response);
  return { matches: data.matches, top_skill_gaps: data.top_skill_gaps ?? [] };
}

export async function simulateJobMatching(resumeId: string): Promise<JobMatch[]> {
  return (await getJobMatchReport(resumeId)).matches;
}

export async function startInterview(
  resumeId: string | undefined,
  jobId: string | undefined,
): Promise<{ sessionId: string; message: string }> {
  const response = await fetch(`${API_BASE}/interview/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ resume_id: resumeId, job_id: jobId }),
  });
  const data = await readJson<StartInterviewResponse>(response);
  return { sessionId: data.session_id, message: data.message };
}

export async function sendInterviewMessage(
  sessionId: string,
  message: string,
): Promise<InterviewChatResponse> {
  const response = await fetch(`${API_BASE}/interview/${encodeURIComponent(sessionId)}/message`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message }),
  });
  const data = await readJson<InterviewMessageResponse>(response);
  return {
    message: data.message,
    stage: data.stage ?? 'qa',
    status: data.status ?? (data.stage === 'summary' ? 'completed' : 'active'),
    qa_count: data.qa_count ?? 0,
    average_score: data.average_score,
    final_feedback: data.final_feedback,
  };
}

export async function listInterviews(): Promise<InterviewSession[]> {
  const response = await fetch(`${API_BASE}/interview`);
  const data = await readJson<InterviewListResponse>(response);
  return data.sessions;
}

export async function getInterviewSession(sessionId: string): Promise<InterviewSessionDetail> {
  const response = await fetch(`${API_BASE}/interview/${encodeURIComponent(sessionId)}`);
  return readJson<InterviewSessionDetail>(response);
}

export async function finishInterview(sessionId: string): Promise<InterviewSession> {
  const response = await fetch(`${API_BASE}/interview/${encodeURIComponent(sessionId)}/finish`, {
    method: 'POST',
  });
  const data = await readJson<{ session: InterviewSession }>(response);
  return data.session;
}
