export interface ApplicationImportCounts {
  rows: number;
  imported: number;
  created: number;
  updated: number;
  unchanged: number;
}

export function formatApplicationImportSummary(result: ApplicationImportCounts): string {
  if (result.rows === 0) return 'CSV 没有可导入的投递记录';
  const parts = [`新增 ${result.created}`, `更新 ${result.updated}`];
  if (result.unchanged > 0) parts.push(`未变化 ${result.unchanged}`);
  return `已导入 ${result.imported} 条投递（${parts.join('，')}）`;
}
