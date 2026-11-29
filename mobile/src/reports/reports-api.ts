import { api, unwrap } from '@/api/client';
import type { components } from '@/api/schema';
import { addDays, formatDate } from '@/utils/dates';

type Schemas = components['schemas'];
export type Report = Schemas['Report'];
export type ReportPage = Schemas['ReportPage'];
export type GenerateReportRequest = Schemas['GenerateReportRequest'];

export const REPORT_PAGE_SIZE = 20;

/** Stored reports, newest generated first */
export function listReports(offset: number): Promise<ReportPage> {
  return unwrap(api.GET('/reports', { params: { query: { limit: REPORT_PAGE_SIZE, offset } } }));
}

export function getReport(reportId: number): Promise<Report> {
  return unwrap(api.GET('/reports/{report_id}', { params: { path: { report_id: reportId } } }));
}

/**
 * Generates the report of a period; the same period again replaces the stored one (same id).
 * 422 `insufficient_data` with fewer than 7 days of history (api-rules.md Reports).
 */
export function generateReport(period: GenerateReportRequest): Promise<Report> {
  return unwrap(api.POST('/reports', { body: period }));
}

/** Monday of the week of `iso` (ISO weeks) */
function monday(iso: string): string {
  const [year, month, day] = iso.split('-').map(Number);
  const weekday = new Date(year, month - 1, day).getDay() || 7;
  return addDays(iso, 1 - weekday);
}

/** The last full Monday–Sunday week before today: a weekly report */
export function lastWeek(today: string): GenerateReportRequest {
  const start = addDays(monday(today), -7);
  return { period_start: start, period_end: addDays(start, 6) };
}

/** The calendar month before today's: a monthly report */
export function lastMonth(today: string): GenerateReportRequest {
  const firstOfThisMonth = `${today.slice(0, 8)}01`;
  const end = addDays(firstOfThisMonth, -1);
  return { period_start: `${end.slice(0, 8)}01`, period_end: end };
}

/** This month from its first day to today: a custom report until the month ends */
export function thisMonth(today: string): GenerateReportRequest {
  return { period_start: `${today.slice(0, 8)}01`, period_end: today };
}

const TYPE_NAMES: Record<Report['report_type'], string> = {
  weekly: 'Weekly report',
  monthly: 'Monthly report',
  custom: 'Report',
};

export const reportTitle = (report: Report) => TYPE_NAMES[report.report_type];

/** "9 Nov 2026 – 15 Nov 2026" */
export const periodText = (start: string, end: string) =>
  start === end ? formatDate(start) : `${formatDate(start)} – ${formatDate(end)}`;

/** A period the server accepts: dates, start not after end, at most 366 days, not after today */
export function periodProblem(period: GenerateReportRequest, today: string): string | null {
  const valid = (iso: string) => /^\d{4}-\d{2}-\d{2}$/.test(iso) && !Number.isNaN(Date.parse(iso));
  if (!valid(period.period_start) || !valid(period.period_end)) {
    return 'Enter both dates as YYYY-MM-DD.';
  }
  if (period.period_end > today) {
    return 'The period cannot end after today.';
  }
  if (period.period_start > period.period_end) {
    return 'The first day must be before the last day.';
  }
  if (addDays(period.period_start, 365) < period.period_end) {
    return 'A report covers at most 366 days.';
  }
  return null;
}
