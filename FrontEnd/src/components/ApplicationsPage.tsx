import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import { Calendar, Download, History as HistoryIcon, KanbanSquare, Trash2, Upload } from 'lucide-react';
import {
  ApplicationHistoryEvent,
  applicationsExportCsvUrl,
  applicationsExportIcsUrl,
  getApplicationHistory,
  getApplications,
  importApplicationsCsv,
  removeApplication,
  setApplicationStatus,
  TrackedApplication,
} from '../lib/applicationsApi';
import {
  applicationStatusLabel,
  formatApplicationEventTime,
} from '../lib/applicationHistory.mts';
import { formatApplicationImportSummary } from '../lib/applicationImport.mts';

const STATUS_COLORS: Record<string, string> = {
  bookmarked: 'bg-gray-100 text-gray-700',
  applied: 'bg-blue-50 text-blue-700',
  replied: 'bg-amber-50 text-amber-700',
  interview: 'bg-purple-50 text-purple-700',
  offer: 'bg-green-50 text-green-700',
  rejected: 'bg-red-50 text-red-600',
};

export default function ApplicationsPage() {
  const [items, setItems] = useState<TrackedApplication[]>([]);
  const [statuses, setStatuses] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [followUps, setFollowUps] = useState<Record<string, string>>({});
  const [openHistory, setOpenHistory] = useState<string | null>(null);
  const [historyByJob, setHistoryByJob] = useState<Record<string, ApplicationHistoryEvent[]>>({});
  const [historyLoading, setHistoryLoading] = useState<string | null>(null);
  const [due, setDue] = useState('');
  const [importing, setImporting] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getApplications(due);
      setItems(data.applications);
      setStatuses(data.statuses);
      setNotes(
        Object.fromEntries(data.applications.map(item => [item.job_id, item.note]))
      );
      setFollowUps(
        Object.fromEntries(data.applications.map(item => [item.job_id, item.follow_up_at ?? '']))
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载失败');
    } finally {
      setLoading(false);
    }
  }, [due]);

  useEffect(() => {
    load();
  }, [load]);

  const loadHistory = useCallback(async (jobId: string) => {
    setHistoryLoading(jobId);
    try {
      const data = await getApplicationHistory(jobId);
      setHistoryByJob(prev => ({ ...prev, [jobId]: data.history }));
    } catch (e) {
      setError(e instanceof Error ? e.message : '历史加载失败');
    } finally {
      setHistoryLoading(current => (current === jobId ? null : current));
    }
  }, []);

  const toggleHistory = (jobId: string) => {
    if (openHistory === jobId) {
      setOpenHistory(null);
      return;
    }
    setOpenHistory(jobId);
    loadHistory(jobId);
  };

  const changeStatus = async (jobId: string, status: string) => {
    try {
      await setApplicationStatus(jobId, status, notes[jobId] ?? '', followUps[jobId] || null);
      setItems(prev => prev.map(item => (item.job_id === jobId ? { ...item, status } : item)));
      if (openHistory === jobId) loadHistory(jobId);
    } catch (e) {
      setError(e instanceof Error ? e.message : '更新失败');
    }
  };

  const saveNote = async (jobId: string) => {
    const item = items.find(i => i.job_id === jobId);
    if (!item) return;
    try {
      await setApplicationStatus(jobId, item.status, notes[jobId] ?? '', followUps[jobId] || null);
      if (openHistory === jobId) loadHistory(jobId);
    } catch (e) {
      setError(e instanceof Error ? e.message : '备注保存失败');
    }
  };

  const saveFollowUp = async (jobId: string, value: string) => {
    const item = items.find(i => i.job_id === jobId);
    if (!item) return;
    try {
      await setApplicationStatus(jobId, item.status, notes[jobId] ?? '', value || null);
      setItems(prev => prev.map(current => (
        current.job_id === jobId ? { ...current, follow_up_at: value || null } : current
      )));
      if (openHistory === jobId) loadHistory(jobId);
    } catch (e) {
      setError(e instanceof Error ? e.message : '跟进日期保存失败');
    }
  };

  const remove = async (jobId: string) => {
    try {
      await removeApplication(jobId);
      setItems(prev => prev.filter(item => item.job_id !== jobId));
      setHistoryByJob(prev => {
        const next = { ...prev };
        delete next[jobId];
        return next;
      });
      if (openHistory === jobId) setOpenHistory(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : '移除失败');
    }
  };

  const importCsv = async (file: File) => {
    setImporting(true);
    setError(null);
    setNotice(null);
    try {
      const result = await importApplicationsCsv(file);
      setNotice(formatApplicationImportSummary(result));
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : '导入失败');
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <div className="flex items-center space-x-3 mb-6">
        <KanbanSquare className="w-6 h-6 text-blue-600" />
        <h1 className="text-2xl font-semibold text-gray-900">投递看板</h1>
        <span className="text-sm text-gray-500">{items.length} 个在跟踪的岗位</span>
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          disabled={importing}
          className="ml-auto inline-flex items-center gap-1 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-blue-600 hover:bg-blue-50 disabled:opacity-60"
        >
          <Upload className="w-4 h-4" /> {importing ? '导入中…' : '导入 CSV'}
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,text/csv"
          aria-label="选择投递 CSV 文件"
          className="hidden"
          onChange={e => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (file) importCsv(file);
          }}
        />
        <a
          href={applicationsExportCsvUrl()}
          download="applications.csv"
          className="inline-flex items-center gap-1 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-blue-600 hover:bg-blue-50"
        >
          <Download className="w-4 h-4" /> 导出 CSV
        </a>
        <a
          href={applicationsExportIcsUrl()}
          download="applications-follow-ups.ics"
          className="inline-flex items-center gap-1 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-blue-600 hover:bg-blue-50"
        >
          <Calendar className="w-4 h-4" /> 导出日历
        </a>
        <select
          aria-label="按跟进日期筛选"
          value={due}
          onChange={e => setDue(e.target.value)}
          className="rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-700"
        >
          <option value="">全部跟进日期</option>
          <option value="overdue">已逾期</option>
          <option value="today">今天到期</option>
        </select>
      </div>

      {error && (
        <div className="mb-4 rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
          <button className="ml-3 underline" onClick={load}>重试</button>
        </div>
      )}

      {notice && (
        <div className="mb-4 rounded-lg bg-green-50 px-4 py-3 text-sm text-green-700">
          {notice}
        </div>
      )}

      {loading ? (
        <div className="py-20 text-center text-gray-500">加载中…</div>
      ) : items.length === 0 ? (
        <div className="py-20 text-center text-gray-500">
          还没有跟踪任何岗位。在岗位匹配页挑一个开始吧。
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
          <table className="min-w-full divide-y divide-gray-200">
            <thead className="bg-gray-50">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">岗位</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">公司</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">状态</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">备注</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">下次跟进</th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">更新于</th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {items.map(item => (
                <Fragment key={item.job_id}>
                <tr className="hover:bg-gray-50">
                  <td className="px-4 py-3 text-sm text-gray-900">{item.job_title || item.job_id}</td>
                  <td className="px-4 py-3 text-sm text-gray-600">{item.company_name}</td>
                  <td className="px-4 py-3">
                    <select
                      value={item.status}
                      onChange={e => changeStatus(item.job_id, e.target.value)}
                      className={`text-xs rounded-full px-2.5 py-1 border-0 cursor-pointer ${STATUS_COLORS[item.status] ?? 'bg-gray-100 text-gray-700'}`}
                    >
                      {statuses.map(s => (
                        <option key={s} value={s}>{applicationStatusLabel(s)}</option>
                      ))}
                    </select>
                  </td>
                  <td className="px-4 py-3">
                    <input
                      value={notes[item.job_id] ?? ''}
                      onChange={e => setNotes(prev => ({ ...prev, [item.job_id]: e.target.value }))}
                      onBlur={() => saveNote(item.job_id)}
                      placeholder="随手记一句…"
                      className="w-full text-sm bg-transparent border-b border-transparent hover:border-gray-200 focus:border-blue-400 outline-none py-1"
                    />
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <input
                        type="date"
                        aria-label={`下次跟进 ${item.job_title || item.job_id}`}
                        value={followUps[item.job_id] ?? ''}
                        onChange={e => {
                          const value = e.target.value;
                          setFollowUps(prev => ({ ...prev, [item.job_id]: value }));
                          saveFollowUp(item.job_id, value);
                        }}
                        className="text-sm text-gray-600 bg-transparent border-b border-transparent hover:border-gray-200 focus:border-blue-400 outline-none py-1"
                      />
                      {item.follow_up_at && item.follow_up_at <= today && (
                        <span className={`whitespace-nowrap text-xs ${item.follow_up_at < today ? 'text-red-600' : 'text-amber-600'}`}>
                          {item.follow_up_at < today ? '已逾期' : '今天'}
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs text-gray-400">{item.updated_at?.slice(0, 10)}</td>
                  <td className="px-4 py-3 text-right">
                    <button
                      onClick={() => toggleHistory(item.job_id)}
                      className={`transition-colors mr-3 ${openHistory === item.job_id ? 'text-blue-600' : 'text-gray-400 hover:text-blue-600'}`}
                      title="状态历史"
                      aria-label={`查看状态历史 ${item.job_title || item.job_id}`}
                      aria-expanded={openHistory === item.job_id}
                    >
                      <HistoryIcon className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => remove(item.job_id)}
                      className="text-gray-400 hover:text-red-500 transition-colors"
                      title="移出看板"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </td>
                </tr>
                {openHistory === item.job_id && (
                  <tr className="bg-slate-50">
                    <td colSpan={7} className="px-4 py-3">
                      {historyLoading === item.job_id ? (
                        <span className="text-xs text-gray-500">历史加载中…</span>
                      ) : (historyByJob[item.job_id] ?? []).length === 0 ? (
                        <span className="text-xs text-gray-500">暂无状态历史</span>
                      ) : (
                        <ol className="space-y-2">
                          {historyByJob[item.job_id].map(event => (
                            <li key={event.id} className="flex flex-wrap items-baseline gap-2 text-sm">
                              <span className={`rounded-full px-2 py-0.5 text-xs ${STATUS_COLORS[event.status] ?? 'bg-gray-100 text-gray-700'}`}>
                                {applicationStatusLabel(event.status)}
                              </span>
                              <span className="text-xs text-gray-400">
                                {formatApplicationEventTime(event.recorded_at)}
                              </span>
                              {event.note && <span className="text-gray-700">{event.note}</span>}
                              {event.follow_up_at && (
                                <span className="text-xs text-gray-500">下次跟进 {event.follow_up_at}</span>
                              )}
                            </li>
                          ))}
                        </ol>
                      )}
                    </td>
                  </tr>
                )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
