import type { JobPosition } from '../types';

export type PostedWithin = 'any' | '7' | '30';
export type JobSort = 'match' | 'newest';

export interface JobFilterOptions {
  selectedKeywords: string[];
  searchQuery: string;
  remoteOnly: boolean;
  postedWithin: PostedWithin;
  now?: number;
}

export function getPostedTime(job: JobPosition): number | null {
  const value = job.publication_date || job.posted_date;
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

export function isRemoteJob(job: JobPosition): boolean {
  return job.remote === true || job.workplace_type?.toLowerCase() === 'remote';
}

export function filterJobs(jobs: JobPosition[], options: JobFilterOptions): JobPosition[] {
  const { selectedKeywords, searchQuery, remoteOnly, postedWithin } = options;
  const now = options.now ?? Date.now();
  let filtered = [...jobs];

  if (selectedKeywords.length > 0) {
    filtered = filtered.filter(job =>
      selectedKeywords.every(keyword =>
        job.required_skills.some(skill =>
          skill.toLowerCase().includes(keyword.toLowerCase())
        )
      )
    );
  }

  if (searchQuery) {
    filtered = filtered.filter(job =>
      job.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
      job.company.toLowerCase().includes(searchQuery.toLowerCase()) ||
      job.description.toLowerCase().includes(searchQuery.toLowerCase())
    );
  }

  if (remoteOnly) {
    filtered = filtered.filter(isRemoteJob);
  }

  if (postedWithin !== 'any') {
    const cutoff = now - Number(postedWithin) * 86_400_000;
    filtered = filtered.filter(job => {
      const postedTime = getPostedTime(job);
      return postedTime !== null && postedTime >= cutoff;
    });
  }

  return filtered;
}

export function sortJobs(
  jobs: JobPosition[],
  scores: Record<string, number>,
  sortBy: JobSort,
): JobPosition[] {
  const sorted = [...jobs];
  if (sortBy === 'newest') {
    return sorted.sort((a, b) => {
      const timeA = getPostedTime(a);
      const timeB = getPostedTime(b);
      if (timeA === null && timeB === null) return 0;
      if (timeA === null) return 1;
      if (timeB === null) return -1;
      return timeB - timeA;
    });
  }
  return sorted.sort((a, b) => (scores[b.id] || 0) - (scores[a.id] || 0));
}
