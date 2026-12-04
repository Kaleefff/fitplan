import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import BodyMetricsScreen from '@/app/body-metrics';
import type { BodyMetrics } from '@/body/body-api';
import { renderWithTheme } from '@/test-utils';
import { isoDate } from '@/utils/dates';

jest.mock('expo-crypto', () => ({ randomUUID: () => '9a4e28ba-2fa1-11d2-883f-0016d3cca427' }));
const mockCompleteProfile = jest.fn();
jest.mock('@/auth/session', () => ({ useSession: () => ({ completeProfile: mockCompleteProfile }) }));

const mockList = jest.fn();
const mockSave = jest.fn();
const mockDelete = jest.fn();
const mockProfile = jest.fn();
jest.mock('@/body/body-api', () => ({
  ...jest.requireActual('@/body/body-api'),
  getBodyMetrics: () => mockList(),
  saveBodyMetrics: (...args: unknown[]) => mockSave(...args),
  deleteBodyMetrics: (...args: unknown[]) => mockDelete(...args),
  getProfile: () => mockProfile(),
}));

const today = isoDate();

const entry = (id: number, date: string, weight: number, extra: Partial<BodyMetrics> = {}): BodyMetrics => ({
  id,
  client_uuid: `1b4e28ba-2fa1-11d2-883f-00000000000${id}`,
  measured_on: date,
  weight,
  waist: null,
  hip: null,
  chest: null,
  bicep: null,
  thigh: null,
  calf: null,
  fat_percentage: null,
  recorded_at: `${date}T07:00:00Z`,
  ...extra,
});

const history = [entry(2, '2026-11-12', 80.1, { waist: 82 }), entry(1, '2026-11-05', 81)];

describe('BodyMetricsScreen (M-17)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockList.mockResolvedValue(history);
    mockProfile.mockResolvedValue({ current_weight: 79.6 });
  });

  it('shows the history newest first and the weight chart', async () => {
    await renderWithTheme(<BodyMetricsScreen />);

    expect(await screen.findByText('12 Nov 2026')).toBeOnTheScreen();
    expect(screen.getByText('Waist 82 cm')).toBeOnTheScreen();
    expect(
      screen.getByLabelText('Weight: 2 values from 5 Nov to 12 Nov. Lowest 80.1 kg, highest 81 kg, last 80.1 kg.'),
    ).toBeOnTheScreen();
  });

  it('saves a weigh-in for today and updates the profile weight (FR-R1 data)', async () => {
    mockSave.mockResolvedValue(entry(3, today, 79.6));
    await renderWithTheme(<BodyMetricsScreen />);
    await screen.findByText('12 Nov 2026');

    await fireEvent.changeText(screen.getByLabelText('Weight'), '79,6');
    await fireEvent.press(screen.getByRole('button', { name: 'Save measurement' }));

    expect(mockSave).toHaveBeenCalledWith({
      client_uuid: '9a4e28ba-2fa1-11d2-883f-0016d3cca427',
      measured_on: today,
      weight: 79.6,
      waist: null,
      hip: null,
      chest: null,
      bicep: null,
      thigh: null,
      calf: null,
      fat_percentage: null,
    });
    expect(await screen.findByText(/^Saved the measurement of/)).toBeOnTheScreen();
    expect(mockList).toHaveBeenCalledTimes(2);
    expect(mockCompleteProfile).toHaveBeenCalledWith({ current_weight: 79.6 });
  });

  it('shows the field errors before sending', async () => {
    await renderWithTheme(<BodyMetricsScreen />);
    await screen.findByText('12 Nov 2026');

    await fireEvent.changeText(screen.getByLabelText('Weight'), '350');
    await fireEvent.press(screen.getByRole('button', { name: 'Add other measurements (optional)' }));
    await fireEvent.changeText(screen.getByLabelText('Body fat'), '120');
    await fireEvent.press(screen.getByRole('button', { name: 'Save measurement' }));

    expect(screen.getByText('Enter from 30 to 300 kg.')).toBeOnTheScreen();
    expect(screen.getByText('Enter from 0 to 100.')).toBeOnTheScreen();
    expect(mockSave).not.toHaveBeenCalled();
  });

  it('changes a saved measurement with its own client_uuid', async () => {
    mockSave.mockResolvedValue(entry(2, '2026-11-12', 80.3));
    await renderWithTheme(<BodyMetricsScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Change the measurement of 12 Nov 2026' }));
    expect(screen.getByLabelText('Waist')).toHaveDisplayValue('82');
    await fireEvent.changeText(screen.getByLabelText('Weight'), '80.3');
    await fireEvent.press(screen.getByRole('button', { name: 'Save measurement' }));

    expect(mockSave).toHaveBeenCalledWith(
      expect.objectContaining({
        client_uuid: '1b4e28ba-2fa1-11d2-883f-000000000002',
        measured_on: '2026-11-12',
        weight: 80.3,
        waist: 82,
      }),
    );
  });

  it('warns that a second measurement replaces the one of that day', async () => {
    await renderWithTheme(<BodyMetricsScreen />);
    await screen.findByText('12 Nov 2026');

    await fireEvent.changeText(screen.getByLabelText('Date'), '2026-11-12');

    expect(screen.getByText('This replaces the measurement saved for that day.')).toBeOnTheScreen();
  });

  it('deletes a measurement after the confirmation', async () => {
    mockDelete.mockResolvedValue(undefined);
    await renderWithTheme(<BodyMetricsScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Delete the measurement of 5 Nov 2026' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Delete' }));

    expect(mockDelete).toHaveBeenCalledWith(expect.objectContaining({ id: 1, client_uuid: expect.any(String) }));
    expect(await screen.findByText('Deleted the measurement of 5 Nov 2026.')).toBeOnTheScreen();
    expect(mockCompleteProfile).toHaveBeenCalled();
  });

  it('shows the server field error next to the field', async () => {
    mockSave.mockRejectedValue(
      new ApiError(422, 'validation_error', 'Invalid', [
        { field: 'body.measured_on', code: 'future_date', message: 'The date is in the future.' },
      ]),
    );
    await renderWithTheme(<BodyMetricsScreen />);
    await screen.findByText('12 Nov 2026');

    await fireEvent.changeText(screen.getByLabelText('Weight'), '80');
    await fireEvent.press(screen.getByRole('button', { name: 'Save measurement' }));

    expect(await screen.findByText('The date is in the future.')).toBeOnTheScreen();
  });

  it('shows the newest 30 measurements first, all on request (M-21)', async () => {
    const days = Array.from({ length: 40 }, (_, i) =>
      entry(100 - i, `2026-10-${String((i % 28) + 1).padStart(2, '0')}`, 80),
    );
    mockList.mockResolvedValue(days);
    await renderWithTheme(<BodyMetricsScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Show all 40 measurements' }));

    expect(screen.getAllByRole('button', { name: /^Delete the measurement of/ })).toHaveLength(40);
  });

  it('invites the first measurement', async () => {
    mockList.mockResolvedValue([]);
    await renderWithTheme(<BodyMetricsScreen />);

    expect(await screen.findByText('No measurements yet. Add your weight above.')).toBeOnTheScreen();
  });
});
