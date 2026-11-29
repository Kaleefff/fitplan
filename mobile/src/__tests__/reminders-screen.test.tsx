import { fireEvent, screen } from '@testing-library/react-native';
import { Linking } from 'react-native';

import RemindersScreen from '@/app/reminders';
import type { DietPlan } from '@/diet/diet-api';
import { notificationWeekday, scheduleReminders, triggerOf } from '@/reminders/notifications';
import { parseTime, proposeReminders, type Reminder, type ReminderInput } from '@/reminders/reminders-api';
import { renderWithTheme } from '@/test-utils';

const mockSchedule = jest.fn((_request: unknown) => Promise.resolve('id'));
const mockCancelAll = jest.fn(() => Promise.resolve());
const mockGetPermissions = jest.fn();
const mockRequestPermissions = jest.fn();
jest.mock('expo-notifications', () => ({
  setNotificationHandler: jest.fn(),
  getPermissionsAsync: () => mockGetPermissions(),
  requestPermissionsAsync: () => mockRequestPermissions(),
  scheduleNotificationAsync: (request: unknown) => mockSchedule(request),
  cancelAllScheduledNotificationsAsync: () => mockCancelAll(),
  setNotificationChannelAsync: jest.fn(() => Promise.resolve()),
  AndroidImportance: { HIGH: 4 },
  SchedulableTriggerInputTypes: { DAILY: 'daily', WEEKLY: 'weekly' },
}));

const mockGetReminders = jest.fn();
const mockSaveReminders = jest.fn();
jest.mock('@/reminders/reminders-api', () => ({
  ...jest.requireActual('@/reminders/reminders-api'),
  getReminders: () => mockGetReminders(),
  saveReminders: (...args: unknown[]) => mockSaveReminders(...args),
}));
const mockTrainingPlan = jest.fn();
jest.mock('@/training/training-api', () => ({
  ...jest.requireActual('@/training/training-api'),
  getActivePlan: () => mockTrainingPlan(),
}));
const mockDietPlan = jest.fn();
jest.mock('@/diet/diet-api', () => ({
  ...jest.requireActual('@/diet/diet-api'),
  getActiveDietPlan: () => mockDietPlan(),
}));

const granted = { granted: true, canAskAgain: true };
const denied = { granted: false, canAskAgain: false };

const trainingPlan = {
  sessions: [
    { id: 2, session_order: 2, session_name: 'Lower body', day_of_week: 4, estimated_duration: 50, exercises: [] },
    { id: 1, session_order: 1, session_name: 'Upper body', day_of_week: 1, estimated_duration: 50, exercises: [] },
  ],
};
const meal = (id: number, day: number, order: number, type: string, time: string) => ({
  id,
  day_index: day,
  meal_type: type,
  meal_order: order,
  planned_time: time,
  planned_cals: 600,
  planned_protein: 30,
  planned_fat: 20,
  planned_carbs: 70,
  items: [],
});
const dietPlan = {
  meals: [
    meal(2, 1, 2, 'lunch', '13:00:00'),
    meal(1, 1, 1, 'breakfast', '08:00:00'),
    meal(9, 2, 1, 'breakfast', '08:00:00'),
  ],
} as unknown as DietPlan;

const saved = (input: ReminderInput, id: number): Reminder => ({ ...input, id, is_enabled: input.is_enabled ?? true });

describe('reminder rules (M-12, FR-P9)', () => {
  it('proposes each training weekday and each meal time of the plans', () => {
    expect(proposeReminders(trainingPlan as never, dietPlan, '18:30:00')).toEqual([
      {
        message_type: 'training_reminder',
        day_of_week: 1,
        time_of_day: '18:30:00',
        message: 'Time for your workout: Upper body',
        is_enabled: true,
      },
      {
        message_type: 'training_reminder',
        day_of_week: 4,
        time_of_day: '18:30:00',
        message: 'Time for your workout: Lower body',
        is_enabled: true,
      },
      {
        message_type: 'meal_reminder',
        day_of_week: null,
        time_of_day: '08:00:00',
        message: 'Time for breakfast',
        is_enabled: true,
      },
      {
        message_type: 'meal_reminder',
        day_of_week: null,
        time_of_day: '13:00:00',
        message: 'Time for lunch',
        is_enabled: true,
      },
    ]);
    expect(proposeReminders(null, null)).toEqual([]);
  });

  it('reads a typed time of day', () => {
    expect(parseTime('7:30')).toBe('07:30:00');
    expect(parseTime('18.05')).toBe('18:05:00');
    expect(parseTime('24:00')).toBeNull();
    expect(parseTime('7')).toBeNull();
  });

  it('turns Monday-first weekdays into the notification weekdays (Sunday first)', () => {
    expect([1, 2, 6, 7].map(notificationWeekday)).toEqual([2, 3, 7, 1]);
    expect(
      triggerOf({
        message_type: 'training_reminder',
        day_of_week: 7,
        time_of_day: '09:05:00',
        message: 'x',
        is_enabled: true,
      }),
    ).toMatchObject({ type: 'weekly', weekday: 1, hour: 9, minute: 5 });
    expect(
      triggerOf({
        message_type: 'meal_reminder',
        day_of_week: null,
        time_of_day: '13:00:00',
        message: 'x',
        is_enabled: true,
      }),
    ).toMatchObject({ type: 'daily', hour: 13, minute: 0 });
  });

  it('schedules only the enabled reminders, and none without permission', async () => {
    mockGetPermissions.mockResolvedValue(granted);
    const list: ReminderInput[] = [
      {
        message_type: 'meal_reminder',
        day_of_week: null,
        time_of_day: '08:00:00',
        message: 'Breakfast',
        is_enabled: true,
      },
      {
        message_type: 'meal_reminder',
        day_of_week: null,
        time_of_day: '13:00:00',
        message: 'Lunch',
        is_enabled: false,
      },
    ];
    expect(await scheduleReminders(list)).toBe(1);
    expect(mockCancelAll).toHaveBeenCalled();
    expect(mockSchedule).toHaveBeenCalledWith(
      expect.objectContaining({ content: { title: 'Meal', body: 'Breakfast' } }),
    );

    mockSchedule.mockClear();
    mockGetPermissions.mockResolvedValue(denied);
    expect(await scheduleReminders(list)).toBe(0);
    expect(mockSchedule).not.toHaveBeenCalled();
  });
});

describe('RemindersScreen (M-12, FR-P9)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockGetPermissions.mockResolvedValue(granted);
    mockGetReminders.mockResolvedValue([]);
    mockSaveReminders.mockImplementation((list: ReminderInput[]) => Promise.resolve(list.map(saved)));
  });

  it('proposes reminders from the plans, saves them and sets them on the phone', async () => {
    mockTrainingPlan.mockResolvedValue(trainingPlan);
    mockDietPlan.mockResolvedValue(dietPlan);
    await renderWithTheme(<RemindersScreen />);

    expect(await screen.findByText('No reminders yet.')).toBeOnTheScreen();
    await fireEvent.changeText(screen.getByLabelText('Training reminder time'), '18:30');
    await fireEvent.press(screen.getByRole('button', { name: 'Suggest reminders' }));
    expect(await screen.findByText('4 reminders from your plans. Save to keep them.')).toBeOnTheScreen();
    expect(screen.getByText('Time for your workout: Upper body')).toBeOnTheScreen();

    // A meal reminder can be turned off before saving
    await fireEvent(screen.getByLabelText('Reminder Every day, 13:00: Time for lunch'), 'valueChange', false);
    await fireEvent.press(screen.getByRole('button', { name: 'Save reminders' }));

    const sent = mockSaveReminders.mock.calls[0][0] as ReminderInput[];
    expect(sent).toHaveLength(4);
    expect(sent.find((r) => r.message === 'Time for lunch')?.is_enabled).toBe(false);
    expect(await screen.findByText('Saved. 3 reminders are set on this phone.')).toBeOnTheScreen();
    expect(mockSchedule).toHaveBeenCalledTimes(3);
  });

  it('adds an own reminder at a typed time', async () => {
    await renderWithTheme(<RemindersScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Add a reminder' }));
    await fireEvent.changeText(screen.getByLabelText('Time'), '25:00');
    await fireEvent.press(screen.getByRole('button', { name: 'Done' }));
    expect(screen.getByText('Enter the time as HH:MM, for example 07:30.')).toBeOnTheScreen();

    await fireEvent.changeText(screen.getByLabelText('Time'), '7:15');
    await fireEvent.changeText(screen.getByLabelText('Message'), 'Physio exercises');
    await fireEvent.press(screen.getByRole('button', { name: 'Done' }));
    await fireEvent.press(screen.getByRole('button', { name: 'Save reminders' }));

    expect(mockSaveReminders).toHaveBeenCalledWith([
      {
        message_type: 'training_reminder',
        day_of_week: null,
        time_of_day: '07:15:00',
        message: 'Physio exercises',
        is_enabled: true,
      },
    ]);
  });

  it('explains a denied permission and opens the system settings', async () => {
    mockGetPermissions.mockResolvedValue(denied);
    mockGetReminders.mockResolvedValue([
      saved(
        {
          message_type: 'meal_reminder',
          day_of_week: null,
          time_of_day: '08:00:00',
          message: 'Breakfast',
          is_enabled: true,
        },
        1,
      ),
    ]);
    const openSettings = jest.spyOn(Linking, 'openSettings').mockResolvedValue(undefined);
    await renderWithTheme(<RemindersScreen />);

    expect(await screen.findByText('Notifications are off')).toBeOnTheScreen();
    await fireEvent.press(screen.getByRole('button', { name: 'Open system settings' }));
    expect(openSettings).toHaveBeenCalled();

    // The reminders still save; the phone shows them once allowed
    await fireEvent(screen.getByLabelText('Reminder Every day, 08:00: Breakfast'), 'valueChange', false);
    await fireEvent.press(screen.getByRole('button', { name: 'Save reminders' }));
    expect(await screen.findByText('Saved. This phone shows them once notifications are allowed.')).toBeOnTheScreen();
    expect(mockSchedule).not.toHaveBeenCalled();
  });

  it('asks for the permission when it was never asked', async () => {
    mockGetPermissions.mockResolvedValue({ granted: false, canAskAgain: true });
    mockRequestPermissions.mockResolvedValue(granted);
    await renderWithTheme(<RemindersScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Allow notifications' }));

    expect(mockRequestPermissions).toHaveBeenCalled();
  });

  it('says when no plan is accepted yet', async () => {
    mockTrainingPlan.mockResolvedValue(null);
    mockDietPlan.mockResolvedValue(null);
    await renderWithTheme(<RemindersScreen />);

    await fireEvent.press(await screen.findByRole('button', { name: 'Suggest reminders' }));

    expect(
      await screen.findByText('Accept a training or diet plan first; reminders follow its days and meals.'),
    ).toBeOnTheScreen();
  });
});
