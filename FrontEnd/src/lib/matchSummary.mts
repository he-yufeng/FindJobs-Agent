export interface JobMatchLike {
  job_id: string;
  match_score: number;
  matched_skills: string[];
  missing_skills?: string[];
}

export interface JobMatchView {
  score: number;
  matched: string[];
  missing: string[];
}

export type SkillRelation = 'matched' | 'missing' | 'unknown';

export function buildMatchViews(matches: JobMatchLike[]): Record<string, JobMatchView> {
  const views: Record<string, JobMatchView> = {};
  for (const match of matches) {
    views[match.job_id] = {
      score: match.match_score,
      matched: [...(match.matched_skills ?? [])],
      missing: [...(match.missing_skills ?? [])],
    };
  }
  return views;
}

export function skillRelation(skill: string, view?: JobMatchView | null): SkillRelation {
  const normalized = skill.trim().toLowerCase();
  if (!view || !normalized) return 'unknown';
  if (view.matched.some((item) => item.trim().toLowerCase() === normalized)) return 'matched';
  if (view.missing.some((item) => item.trim().toLowerCase() === normalized)) return 'missing';
  return 'unknown';
}
