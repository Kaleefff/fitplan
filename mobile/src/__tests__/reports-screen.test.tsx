import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import ReportScreen from '@/app/report/[id]';
import ReportsScreen from '@/app/reports';
import { lastWeek, type Report } from '@/reports/reports-api';
import { renderWithTheme } from '@/test-utils';
import { isoDate } from '@/utils/dates';

const mockPush = jest.fn();
let mockParams: { id?: string } = {};
jest.mock('expo-router', () => ({
  router: { push: (...args: unknown[]) => mockPush(...args) },
  useLocalSearchParams: () => mockParams,
}));

const mockList = jest.fn();
const mockGet = jest.fn();
const mockGenerate = jest.fn();
jest.mock('@/reports/reports-api', () => ({
  ...jest.requireActual('@/reports/reports-api'),
  listReports: (...args: unknown[]) => mockList(...args),
  getReport: (...args: unknown[]) => mockGet(...args),
  generateReport: (...args: unknown[]) => mockGenerate(...args),
}));
const mockShareFile = jest.fn();
jest.mock('@/reports/report-export', () => ({
  ...jest.requireActual('@/reports/report-export'),
  shareReportFile: (...args: unknown[]) => mockShareFile(...args),
}));

const report = (id: number, extra: Partial<Report> = {}): Report => ({
  id,
  report_type: 'weekly',
  report_period_start: '2026-11-09',
  report_period_end: '2026-11-15',
  weight_difference: -0.6,
  training_volume: 12940,
  training_sessions_completed: 3,
  training_sessions_planned: 4,
  workout_compliance_pct: 75,
  diet_compliance_pct: 57.1,
  avg_cals_daily: 2450,
  key_lifts: [{ exercise_id: 5, exercise_name: 'Barbell back squat', first_e1rm: 80, best_e1rm: 85.3 }],
  estimated_goal_completion_date: '2027-01-20',
  irregular_data: true,
  is_auto: false,
  generated_at: '2026-11-16T08:00:00Z',
  ...extra,
});

const page = (items: Report[], total = items.length, offset = 0) => ({ items, total, limit: 20, offset });

describe('ReportsScreen (M-19)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams = {};
  });

  it('lists the stored reports and opens one', async () => {
    mockList.mockResolvedValue(page([report(2), report(1, { report_type: 'monthly', weight_difference: null })]));
    await renderWithTheme(<ReportsScreen />);

    const weekly = await screen.findByRole('button', {
      name: 'Weekly report, 9 Nov 2026 – 15 Nov 2026, −0.6 kg, 3 workouts',
    });
    expect(screen.getByRole('button', { name: /^Monthly report, .*, 3 workouts$/ })).toBeOnTheScreen();
    await fireEvent.press(weekly);

    expect(mockPush).toHaveBeenCalledWith({ pathname: '/report/[id]', params: { id: '2' } });
  });

  it('generates the report of last week and opens it', async () => {
    mockList.mockResolvedValue(page([]));
    mockGenerate.mockResolvedValue(report(7));
    await renderWithTheme(<ReportsScreen />);

    expect(await screen.findByText('No reports yet. Generate your first one above.')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Generate report' }));

    expect(mockGenerate).toHaveBeenCalledWith(lastWeek(isoDate()));
    expect(mockPush).toHaveBeenCalledWith({ pathname: '/report/[id]', params: { id: '7' } });
    expect(mockList).toHaveBeenCalledTimes(2);
  });

  it('checks other dates before sending', async () => {
    mockList.mockResolvedValue(page([]));
    await renderWithTheme(<ReportsScreen />);
    await screen.findByText('No reports yet. Generate your first one above.');

    await fireEvent.press(screen.getByRole('radio', { name: 'Other dates' }));
    await fireEvent.changeText(screen.getByLabelText('First day'), '2026-13-01');
    await fireEvent.press(screen.getByRole('button', { name: 'Generate report' }));

    expect(screen.getByText('Enter both dates as YYYY-MM-DD.')).toBeOnTheScreen();
    expect(mockGenerate).not.toHaveBeenCalled();
  });

  it('explains the minimum history (FR-R5)', async () => {
    mockList.mockResolvedValue(page([]));
    mockGenerate.mockRejectedValue(new ApiError(422, 'insufficient_data', 'Not enough data'));
    await renderWithTheme(<ReportsScreen />);
    await screen.findByText('No reports yet. Generate your first one above.');

    await fireEvent.press(screen.getByRole('radio', { name: 'Last month' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Generate report' }));

    expect(
      await screen.findByText('Reports start after 7 days with any record: a workout, a logged meal or a weigh-in.'),
    ).toBeOnTheScreen();
  });

  it('loads the next page of reports', async () => {
    mockList
      .mockResolvedValueOnce(page([report(3)], 2))
      .mockResolvedValueOnce(
        page([report(2, { report_period_start: '2026-11-02', report_period_end: '2026-11-08' })], 2, 1),
      );
    await renderWithTheme(<ReportsScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Show more reports' }));

    expect(mockList).toHaveBeenLastCalledWith(1);
    expect(await screen.findByText('2 Nov 2026 – 8 Nov 2026')).toBeOnTheScreen();
    expect(screen.queryByRole('button', { name: 'Show more reports' })).not.toBeOnTheScreen();
  });
});

describe('ReportScreen (M-19)', () => {
  beforeEach(() => jest.clearAllMocks());

  it('shows the figures of the API', async () => {
    mockParams = { id: '2' };
    mockGet.mockResolvedValue(report(2));
    await renderWithTheme(<ReportScreen />);

    expect(await screen.findByLabelText('Weight change: −0.6 kg')).toBeOnTheScreen();
    expect(mockGet).toHaveBeenCalledWith(2);
    expect(screen.getByLabelText('Workouts done: 3 of 4')).toBeOnTheScreen();
    expect(screen.getByLabelText('Workout plan done: 75 %')).toBeOnTheScreen();
    expect(screen.getByLabelText('Diet days on target: 57.1 %')).toBeOnTheScreen();
    expect(screen.getByLabelText('Average calories: 2,450 kcal')).toBeOnTheScreen();
    expect(screen.getByLabelText('Tonnage: 12.9K kg')).toBeOnTheScreen();
    expect(screen.getByText('Target weight around 20 Jan 2027')).toBeOnTheScreen();
    expect(screen.getByText('Irregular data: the date is only a rough guess.')).toBeOnTheScreen();
    expect(screen.getByText('80 → 85.3 kg')).toBeOnTheScreen();
  });

  it('shows a dash for a figure without data', async () => {
    mockParams = { id: '2' };
    mockGet.mockResolvedValue(
      report(2, { diet_compliance_pct: null, avg_cals_daily: null, training_sessions_planned: 0, key_lifts: [] }),
    );
    await renderWithTheme(<ReportScreen />);

    expect(await screen.findByLabelText('Diet days on target: –')).toBeOnTheScreen();
    expect(screen.getByLabelText('Workouts done: 3')).toBeOnTheScreen();
    expect(screen.queryByText('Key lifts')).not.toBeOnTheScreen();
  });

  it('exports the report as PDF or CSV through the share menu (FR-R6)', async () => {
    mockParams = { id: '2' };
    mockGet.mockResolvedValue(report(2));
    mockShareFile.mockResolvedValue('shared');
    await renderWithTheme(<ReportScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Export as PDF' }));
    expect(mockShareFile).toHaveBeenLastCalledWith(expect.objectContaining({ id: 2 }), 'pdf');
    await fireEvent.press(screen.getByRole('button', { name: 'Export as CSV' }));
    expect(mockShareFile).toHaveBeenLastCalledWith(expect.objectContaining({ id: 2 }), 'csv');
  });

  it('explains why a report cannot be exported', async () => {
    mockParams = { id: '2' };
    mockGet.mockResolvedValue(report(2));
    mockShareFile.mockResolvedValueOnce('unavailable');
    await renderWithTheme(<ReportScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Export as PDF' }));
    expect(
      await screen.findByText('This phone cannot share files, so the report cannot be exported here.'),
    ).toBeOnTheScreen();

    mockShareFile.mockRejectedValueOnce(new ApiError(404, 'not_found', 'Not found'));
    await fireEvent.press(screen.getByRole('button', { name: 'Export as CSV' }));
    expect(await screen.findByText('This report does not exist anymore.')).toBeOnTheScreen();

    mockShareFile.mockRejectedValueOnce(new ApiError(0, 'network_error', 'No connection'));
    await fireEvent.press(screen.getByRole('button', { name: 'Export as CSV' }));
    expect(
      await screen.findByText('Cannot reach the server. Check your internet connection and try again.'),
    ).toBeOnTheScreen();

    mockShareFile.mockRejectedValueOnce(new Error('Disk full'));
    await fireEvent.press(screen.getByRole('button', { name: 'Export as PDF' }));
    expect(await screen.findByText('The file could not be saved on this phone. Try again.')).toBeOnTheScreen();
  });

  it('says when the report is gone', async () => {
    mockParams = { id: '9' };
    mockGet.mockRejectedValue(new ApiError(404, 'not_found', 'Not found'));
    await renderWithTheme(<ReportScreen />);

    expect(await screen.findByText('This report does not exist anymore.')).toBeOnTheScreen();
  });
});
