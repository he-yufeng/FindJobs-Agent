export interface Resume {
  id: string;
  user_id: string;
  file_name: string;
  file_url: string;
  extracted_info: {
    name?: string;
    email?: string;
    phone?: string;
    education?: Array<{
      school: string;
      degree: string;
      major: string;
      year: string;
    }>;
    experience?: Array<{
      company: string;
      position: string;
      duration: string;
      description: string;
    }>;
  };
  upload_date: string;
  status: 'processing' | 'completed' | 'failed';
}

export interface ResumeSkill {
  id: string;
  resume_id: string;
  skill_name: string;
  score: number;
  category: string;
}

export interface JobPosition {
  id: string;
  title: string;
  company: string;
  description: string;
  required_skills: string[];
  location: string;
  salary_range: string;
  posted_date: string;
  publication_date?: string;
  expiry_date?: string;
  remote?: boolean;
  workplace_type?: string;
  seniority?: string;
  job_level1?: string;
  job_level2?: string;
  min_degree?: string;
  major_requirement?: string;
  requirements?: string;
  category?: string;
  apply_url?: string;
  source_url?: string;
}

export type SkillMatchDetail = Record<string, string | number | boolean | null>;

export interface JobMatch {
  id?: string;
  resume_id?: string;
  job_id: string;
  match_score: number;
  matched_skills: string[];
  missing_skills: string[];
  created_at?: string;
  job?: JobPosition;
  match_details?: {
    match_count: number;
    total_job_skills: number;
    match_rate: number;
    avg_resume_score: number;
    matched_skills_detail: SkillMatchDetail[];
  };
}

export interface TopSkillGap {
  skill: string;
  job_count: number;
}

export interface InterviewSession {
  id: string;
  resume_id: string | null;
  job_id?: string | null;
  started_at: string;
  finished_at?: string | null;
  status: 'active' | 'completed';
  stage?: string;
  qa_count?: number;
  max_qa?: number;
  message_count?: number;
  average_score?: number | null;
  final_feedback?: string | null;
}

export interface InterviewMessage {
  id: string;
  session_id: string;
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
}
