export const APPLICATION_STATUS_LABELS: Record<string, string> = {
  bookmarked: '已收藏',
  applied: '已投递',
  replied: '有回复',
  interview: '面试中',
  offer: '已拿 Offer',
  rejected: '已拒绝',
};

export function applicationStatusLabel(status: string): string {
  return APPLICATION_STATUS_LABELS[status] ?? status;
}

export function formatApplicationEventTime(recordedAt: string): string {
  if (!recordedAt) return '时间未知';
  const match = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(recordedAt);
  if (!match) return recordedAt;
  const zone = /(Z|\+00:00)$/.test(recordedAt) ? ' UTC' : '';
  return `${match[1]} ${match[2]}${zone}`;
}
