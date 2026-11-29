import { lastMonth, lastWeek, periodProblem, periodText, thisMonth } from '@/reports/reports-api';

describe('report periods (M-19)', () => {
  it('picks the last full Monday–Sunday week (a weekly report)', () => {
    // Wednesday 18 Nov 2026
    expect(lastWeek('2026-11-18')).toEqual({ period_start: '2026-11-09', period_end: '2026-11-15' });
    // On a Monday and a Sunday the last full week is still the one before
    expect(lastWeek('2026-11-16')).toEqual({ period_start: '2026-11-09', period_end: '2026-11-15' });
    expect(lastWeek('2026-11-22')).toEqual({ period_start: '2026-11-09', period_end: '2026-11-15' });
  });

  it('picks the previous calendar month (a monthly report), also across a year', () => {
    expect(lastMonth('2026-11-18')).toEqual({ period_start: '2026-10-01', period_end: '2026-10-31' });
    expect(lastMonth('2026-03-05')).toEqual({ period_start: '2026-02-01', period_end: '2026-02-28' });
    expect(lastMonth('2027-01-10')).toEqual({ period_start: '2026-12-01', period_end: '2026-12-31' });
    expect(thisMonth('2026-11-18')).toEqual({ period_start: '2026-11-01', period_end: '2026-11-18' });
  });

  it('checks a period as the server does', () => {
    const today = '2026-11-18';
    expect(periodProblem({ period_start: '2026-11-01', period_end: '2026-11-18' }, today)).toBeNull();
    expect(periodProblem({ period_start: '1.11.2026', period_end: today }, today)).toMatch(/YYYY-MM-DD/);
    expect(periodProblem({ period_start: '2026-11-01', period_end: '2026-11-19' }, today)).toMatch(/after today/);
    expect(periodProblem({ period_start: '2026-11-10', period_end: '2026-11-09' }, today)).toMatch(/before the last/);
    expect(periodProblem({ period_start: '2025-11-17', period_end: '2026-11-18' }, today)).toMatch(/366 days/);
    expect(periodProblem({ period_start: '2025-11-18', period_end: '2026-11-18' }, today)).toBeNull();
  });

  it('writes a period for people', () => {
    expect(periodText('2026-11-09', '2026-11-15')).toBe('9 Nov 2026 – 15 Nov 2026');
    expect(periodText('2026-11-09', '2026-11-09')).toBe('9 Nov 2026');
  });
});
