import { useState, useEffect, useCallback } from 'react';
import { Search, MapPin, DollarSign, CheckCircle2, ChevronLeft, ChevronRight, MessageSquare, Bookmark, BookmarkCheck, Calendar } from 'lucide-react';
import { JobPosition, TopSkillGap } from '../types';
import { getJobs, getJobMatchReport } from '../lib/mockApi';
import { getApplications, removeApplication, setApplicationStatus } from '../lib/applicationsApi';
import { filterJobs, sortJobs, type JobSort, type PostedWithin } from '../lib/jobFilters';
import { buildMatchViews, skillRelation, type JobMatchView } from '../lib/matchSummary.mts';

const ITEMS_PER_PAGE = 4;

interface JobsPageProps {
  onStartInterview: (job: JobPosition) => void;
}

export default function JobsPage({ onStartInterview }: JobsPageProps) {
  const [jobs, setJobs] = useState<JobPosition[]>([]);
  const [filteredJobs, setFilteredJobs] = useState<JobPosition[]>([]);
  const [selectedKeywords, setSelectedKeywords] = useState<string[]>([]);
  const [availableKeywords, setAvailableKeywords] = useState<string[]>([]);
  const [showAllKeywords, setShowAllKeywords] = useState(false);
  const [matchScores, setMatchScores] = useState<Record<string, number>>({});
  const [matchViews, setMatchViews] = useState<Record<string, JobMatchView>>({});
  const [topSkillGaps, setTopSkillGaps] = useState<TopSkillGap[]>([]);
  const [loading, setLoading] = useState(true);
  const [currentPage, setCurrentPage] = useState(1);
  const [searchQuery, setSearchQuery] = useState('');
  const [remoteOnly, setRemoteOnly] = useState(false);
  const [postedWithin, setPostedWithin] = useState<PostedWithin>('any');
  const [sortBy, setSortBy] = useState<JobSort>('match');
  const [resumeId, setResumeId] = useState<string | null>(null);
  const [trackedIds, setTrackedIds] = useState<Set<string>>(new Set());

  const loadJobs = useCallback(async () => {
    try {
      const jobsData = await getJobs();
      setJobs(jobsData);
      setFilteredJobs(jobsData);

      // 统计每个技能在所有岗位中出现的频率
      const skillCountMap = new Map<string, number>();
      jobsData.forEach(job => {
        job.required_skills.forEach(skill => {
          const trimmed = skill.trim();
          if (trimmed) {
            skillCountMap.set(trimmed, (skillCountMap.get(trimmed) || 0) + 1);
          }
        });
      });
      // 按频率降序排序，只取前50个高频技能
      const skillsArray = Array.from(skillCountMap.entries())
        .sort((a, b) => b[1] - a[1]) // 按频率降序
        .slice(0, 50)
        .map(([skill]) => skill); // 只取技能名
      setAvailableKeywords(skillsArray);
    } catch (error) {
      console.error('Error loading jobs:', error);
    } finally {
      setLoading(false);
    }
  }, []);

  const applyFiltersAndSort = useCallback((jobsToFilter: JobPosition[], scores: Record<string, number>) => {
    const filtered = filterJobs(jobsToFilter, {
      selectedKeywords,
      searchQuery,
      remoteOnly,
      postedWithin,
    });
    setFilteredJobs(sortJobs(filtered, scores, sortBy));
  }, [remoteOnly, postedWithin, searchQuery, selectedKeywords, sortBy]);

  const loadMatchScores = useCallback(async () => {
    if (!resumeId) return;

    try {
      const report = await getJobMatchReport(resumeId);
      const views = buildMatchViews(report.matches);
      const scoreMap: Record<string, number> = {};

      Object.entries(views).forEach(([jobId, view]) => {
        scoreMap[jobId] = view.score;
      });

      setMatchViews(views);
      setTopSkillGaps(report.top_skill_gaps);
      setMatchScores(scoreMap);
    } catch (error) {
      console.error('Error loading match scores:', error);
    }
  }, [resumeId]);

  useEffect(() => {
    // 从localStorage获取resume_id
    const savedResumeId = localStorage.getItem('current_resume_id');
    if (savedResumeId) {
      setResumeId(savedResumeId);
    }
    loadJobs();
    getApplications()
      .then(data => setTrackedIds(new Set(data.applications.map(item => item.job_id))))
      .catch(() => {});
  }, [loadJobs]);

  const toggleTrack = async (job: JobPosition) => {
    const tracked = trackedIds.has(job.id);
    try {
      if (tracked) {
        await removeApplication(job.id);
      } else {
        await setApplicationStatus(job.id, 'bookmarked', '');
      }
      setTrackedIds(prev => {
        const next = new Set(prev);
        if (tracked) {
          next.delete(job.id);
        } else {
          next.add(job.id);
        }
        return next;
      });
    } catch (error) {
      console.error('Error updating board:', error);
    }
  };

  useEffect(() => {
    // 使用当前的matchScores进行排序
    applyFiltersAndSort(jobs, matchScores);
  }, [jobs, matchScores, applyFiltersAndSort]);

  useEffect(() => {
    setCurrentPage(1);
  }, [searchQuery, selectedKeywords, remoteOnly, postedWithin, sortBy]);

  useEffect(() => {
    if (resumeId && jobs.length > 0) {
      loadMatchScores();
    }
  }, [resumeId, jobs.length, loadMatchScores]);


  const toggleKeyword = (keyword: string) => {
    setSelectedKeywords(prev =>
      prev.includes(keyword)
        ? prev.filter(k => k !== keyword)
        : [...prev, keyword]
    );
  };

  const totalPages = Math.ceil(filteredJobs.length / ITEMS_PER_PAGE);
  const startIndex = (currentPage - 1) * ITEMS_PER_PAGE;
  const paginatedJobs = filteredJobs.slice(startIndex, startIndex + ITEMS_PER_PAGE);

  // 生成智能分页显示的页码数组
  const getDisplayPages = (): (number | string)[] => {
    if (totalPages <= 7) {
      // 如果总页数少于等于7，显示所有页码
      return Array.from({ length: totalPages }, (_, i) => i + 1);
    }

    const pages: (number | string)[] = [];
    const delta = 2; // 当前页前后各显示2页

    // 总是显示第一页
    pages.push(1);

    // 计算当前页附近的页码范围
    const start = Math.max(2, currentPage - delta);
    const end = Math.min(totalPages - 1, currentPage + delta);

    // 如果第一页和当前页附近有间隔，添加省略号
    if (start > 2) {
      pages.push('...');
    }

    // 添加当前页附近的页码
    for (let i = start; i <= end; i++) {
      pages.push(i);
    }

    // 如果当前页附近和最后一页有间隔，添加省略号
    if (end < totalPages - 1) {
      pages.push('...');
    }

    // 总是显示最后一页（如果总页数大于1）
    if (totalPages > 1) {
      pages.push(totalPages);
    }

    return pages;
  };

  const displayPages = getDisplayPages();

  if (loading) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600 mx-auto"></div>
          <p className="mt-4 text-gray-600">加载岗位信息...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-50 py-8">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="mb-8">
          <h1 className="text-3xl font-bold text-gray-900 mb-2">岗位匹配</h1>
          <p className="text-gray-600">根据您的技能和偏好，为您推荐最合适的岗位</p>
        </div>

        <div className="bg-white rounded-xl shadow-sm p-6 mb-6">
          <div className="mb-6">
            <label className="block text-sm font-medium text-gray-700 mb-2">搜索岗位</label>
            <div className="relative">
              <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-gray-400 w-5 h-5" />
              <input
                type="text"
                placeholder="搜索职位名称、公司或描述..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full pl-10 pr-4 py-3 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
              />
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-3">筛选技能关键词</label>
            <div className="flex flex-wrap gap-2">
            {(
              showAllKeywords
                ? availableKeywords
                : availableKeywords.slice(0, 12)
            ).map(keyword => {
              const isSelected = selectedKeywords.includes(keyword);
                return (
                  <button
                  key={keyword}
                  onClick={() => toggleKeyword(keyword)}
                    className={`
                      px-4 py-2 rounded-full text-sm font-medium transition-all
                      ${isSelected
                        ? 'bg-blue-600 text-white shadow-sm'
                        : 'bg-gray-100 text-gray-700 hover:bg-gray-200'
                      }
                    `}
                  >
                    {isSelected && <CheckCircle2 className="inline w-4 h-4 mr-1" />}
                    {keyword}
                  </button>
                );
              })}
            </div>
            <div className="mt-3 flex gap-4">
              {availableKeywords.length > 12 && (
                <button
                  onClick={() => setShowAllKeywords(prev => !prev)}
                  className="text-sm text-blue-600 hover:text-blue-700 font-medium"
                >
                  {showAllKeywords ? '收起关键词' : `展开更多关键词（共 ${availableKeywords.length} 个）`}
                </button>
              )}
              {selectedKeywords.length > 0 && (
                <button
                  onClick={() => setSelectedKeywords([])}
                  className="text-sm text-blue-600 hover:text-blue-700 font-medium"
                >
                  清除所有筛选
                </button>
              )}
            </div>
          </div>

          <div className="mt-6 pt-4 border-t border-gray-100 flex flex-wrap items-center gap-6">
            <label className="flex items-center gap-2 text-sm text-gray-700 cursor-pointer">
              <input
                type="checkbox"
                checked={remoteOnly}
                onChange={(e) => setRemoteOnly(e.target.checked)}
                className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
              />
              只看远程
            </label>
            <label className="flex items-center gap-2 text-sm text-gray-700">
              发布时间
              <select
                value={postedWithin}
                onChange={(e) => setPostedWithin(e.target.value as PostedWithin)}
                className="rounded-lg border border-gray-300 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="any">不限</option>
                <option value="7">近 7 天</option>
                <option value="30">近 30 天</option>
              </select>
            </label>
            <label className="flex items-center gap-2 text-sm text-gray-700">
              排序
              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as JobSort)}
                className="rounded-lg border border-gray-300 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="match">匹配度优先</option>
                <option value="newest">最新发布</option>
              </select>
            </label>
          </div>
        </div>

        {Object.keys(matchScores).length > 0 && topSkillGaps.length > 0 && (
          <div className="bg-white rounded-xl shadow-sm p-6 mb-6" aria-label="技能缺口汇总">
            <h2 className="text-lg font-semibold text-gray-900 mb-1">优先补齐的技能</h2>
            <p className="text-sm text-gray-500 mb-4">
              汇总当前岗位列表中简历尚未覆盖的要求，数字是对应岗位数。
            </p>
            <div className="flex flex-wrap gap-2">
              {topSkillGaps.map(gap => (
                <span
                  key={gap.skill}
                  className="inline-flex items-center gap-2 rounded-full bg-amber-50 px-3 py-1 text-sm text-amber-800 border border-amber-200"
                >
                  {gap.skill}
                  <span className="rounded-full bg-white px-1.5 py-0.5 text-xs font-semibold text-amber-700">
                    {gap.job_count} 个岗位
                  </span>
                </span>
              ))}
            </div>
          </div>
        )}

        <div className="mb-4 flex items-center justify-between">
          <p className="text-gray-600">
            找到 <span className="font-semibold text-gray-900">{filteredJobs.length}</span> 个匹配岗位
          </p>
        </div>

        <div className="space-y-4 mb-6">
          {paginatedJobs.map(job => {
            const matchScore = matchScores[job.id] || 0;
            const matchView = matchViews[job.id];
            return (
              <div key={job.id} className="bg-white rounded-xl shadow-sm hover:shadow-md transition-all p-6 border border-transparent hover:border-blue-100">
                <div className="flex items-start gap-4 mb-4">
                  {/* Match score circle */}
                  <div className="flex-shrink-0 relative w-16 h-16">
                    <svg className="w-16 h-16 -rotate-90" viewBox="0 0 64 64">
                      <circle cx="32" cy="32" r="28" fill="none" stroke="#e5e7eb" strokeWidth="5" />
                      <circle cx="32" cy="32" r="28" fill="none"
                        stroke={matchScore >= 90 ? '#22c55e' : matchScore >= 75 ? '#3b82f6' : matchScore >= 60 ? '#eab308' : '#9ca3af'}
                        strokeWidth="5" strokeLinecap="round"
                        strokeDasharray={`${matchScore * 1.76} 176`}
                      />
                    </svg>
                    <div className="absolute inset-0 flex items-center justify-center">
                      <span className="text-sm font-bold text-gray-900">{matchScore}%</span>
                    </div>
                  </div>
                  <div className="flex-1 min-w-0">
                    <h3 className="text-xl font-semibold text-gray-900 mb-1">{job.title}</h3>
                    <p className="text-gray-600 font-medium">{job.company}</p>
                  </div>
                </div>

                <p className="text-gray-600 mb-4 leading-relaxed line-clamp-3">{job.description}</p>

                <div className="flex flex-wrap items-center gap-4 mb-4 text-sm text-gray-600">
                  <div className="flex items-center space-x-1">
                    <MapPin className="w-4 h-4" />
                    <span>{job.location}</span>
                  </div>
                  <div className="flex items-center space-x-1">
                    <DollarSign className="w-4 h-4" />
                    <span>{job.salary_range}</span>
                  </div>
                  {job.posted_date && (
                    <div className="flex items-center space-x-1">
                      <Calendar className="w-4 h-4" />
                      <span>{job.posted_date}</span>
                    </div>
                  )}
                  {job.remote && (
                    <span className="px-2 py-0.5 rounded-full bg-green-50 text-green-700 text-xs font-medium">
                      远程
                    </span>
                  )}
                </div>

                <div>
                  <div className="flex flex-wrap items-center gap-2 mb-2">
                    <p className="text-sm font-medium text-gray-700">技能要求：</p>
                    {matchView && (
                      <span className="text-xs text-gray-500">
                        已匹配 {matchView.matched.length} 项
                        {matchView.missing.length > 0 ? `，待补齐 ${matchView.missing.length} 项` : ''}
                        （绿色已匹配，黄色待补齐）
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {job.required_skills.map((skill, index) => {
                      const relation = skillRelation(skill, matchView);
                      const skillClass = relation === 'matched'
                        ? 'bg-green-50 text-green-700 border border-green-200'
                        : relation === 'missing'
                          ? 'bg-amber-50 text-amber-700 border border-amber-200'
                          : selectedKeywords.some(k => skill.toLowerCase().includes(k.toLowerCase()))
                            ? 'bg-blue-100 text-blue-700 font-medium'
                            : 'bg-gray-100 text-gray-700';
                      return (
                        <span
                          key={index}
                          className={`px-3 py-1 rounded-full text-sm ${skillClass}`}
                        >
                          {skill}
                        </span>
                      );
                    })}
                  </div>
                </div>

                <div className="mt-4 pt-4 border-t border-gray-200 flex flex-wrap gap-3">
                  <button
                    className="px-6 py-2.5 bg-gradient-to-r from-purple-600 to-blue-600 text-white rounded-lg hover:from-purple-700 hover:to-blue-700 transition-all font-medium shadow-sm hover:shadow-md flex items-center space-x-2"
                    onClick={() => onStartInterview(job)}
                  >
                    <MessageSquare className="w-4 h-4" />
                    <span>模拟面试</span>
                  </button>
                  <button
                    className={`px-6 py-2.5 rounded-lg transition-colors font-medium flex items-center space-x-2 border ${
                      trackedIds.has(job.id)
                        ? 'border-amber-300 bg-amber-50 text-amber-700 hover:bg-amber-100'
                        : 'border-gray-300 bg-white text-gray-700 hover:bg-gray-50'
                    }`}
                    onClick={() => toggleTrack(job)}
                  >
                    {trackedIds.has(job.id) ? (
                      <BookmarkCheck className="w-4 h-4" />
                    ) : (
                      <Bookmark className="w-4 h-4" />
                    )}
                    <span>{trackedIds.has(job.id) ? '已收藏' : '收藏'}</span>
                  </button>
                  <button
                    className="px-6 py-2.5 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors font-medium disabled:opacity-50 disabled:cursor-not-allowed"
                    disabled={!job.apply_url}
                    onClick={() => {
                      if (job.apply_url) {
                        window.open(job.apply_url, '_blank', 'noopener,noreferrer');
                      }
                    }}
                  >
                    申请职位
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        {totalPages > 1 && (
          <div className="flex items-center justify-center space-x-2">
            <button
              onClick={() => setCurrentPage(prev => Math.max(1, prev - 1))}
              disabled={currentPage === 1}
              className="p-2 rounded-lg border border-gray-300 hover:bg-gray-50 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <ChevronLeft className="w-5 h-5" />
            </button>

            <div className="flex space-x-1">
              {displayPages.map((page, index) => {
                if (page === '...') {
                  return (
                    <span
                      key={`ellipsis-${index}`}
                      className="px-2 text-gray-500"
                    >
                      ...
                    </span>
                  );
                }
                return (
                  <button
                    key={page}
                    onClick={() => setCurrentPage(page as number)}
                    className={`
                      w-10 h-10 rounded-lg font-medium transition-colors
                      ${currentPage === page
                        ? 'bg-blue-600 text-white'
                        : 'bg-white border border-gray-300 text-gray-700 hover:bg-gray-50'
                      }
                    `}
                  >
                    {page}
                  </button>
                );
              })}
            </div>

            <button
              onClick={() => setCurrentPage(prev => Math.min(totalPages, prev + 1))}
              disabled={currentPage === totalPages}
              className="p-2 rounded-lg border border-gray-300 hover:bg-gray-50 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <ChevronRight className="w-5 h-5" />
            </button>
          </div>
        )}

        {filteredJobs.length === 0 && (
          <div className="bg-white rounded-xl shadow-sm p-12 text-center">
            <Search className="w-12 h-12 text-gray-400 mx-auto mb-4" />
            <h3 className="text-lg font-medium text-gray-900 mb-2">未找到匹配的岗位</h3>
            <p className="text-gray-600">尝试调整您的筛选条件或搜索关键词</p>
          </div>
        )}
      </div>
    </div>
  );
}
