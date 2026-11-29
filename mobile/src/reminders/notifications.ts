import * as Notifications from 'expo-notifications';
import { Platform } from 'react-native';

import { onClearUserData } from '@/auth/local-data';
import type { ReminderInput } from '@/reminders/reminders-api';

const CHANNEL_ID = 'reminders';

export type Permission = 'granted' | 'undetermined' | 'denied';

// A reminder that fires while the app is open is shown as well
Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

// Reminders of a signed-out or deleted account must not keep firing (FR-U5)
onClearUserData(() => Notifications.cancelAllScheduledNotificationsAsync());

const toPermission = (status: { granted: boolean; canAskAgain: boolean }): Permission =>
  status.granted ? 'granted' : status.canAskAgain ? 'undetermined' : 'denied';

export async function getPermission(): Promise<Permission> {
  return toPermission(await Notifications.getPermissionsAsync());
}

/** Asks once; after a refusal Android and iOS only allow a change in the system settings */
export async function requestPermission(): Promise<Permission> {
  const current = await Notifications.getPermissionsAsync();
  if (current.granted || !current.canAskAgain) {
    return toPermission(current);
  }
  return toPermission(await Notifications.requestPermissionsAsync());
}

/** day_of_week 1 = Monday … 7 = Sunday; the notification weekday is 1 = Sunday … 7 = Saturday */
export const notificationWeekday = (dayOfWeek: number) => (dayOfWeek % 7) + 1;

/** The trigger of a reminder at its wall-clock time, weekly on its day or every day */
export function triggerOf(reminder: ReminderInput): Notifications.SchedulableNotificationTriggerInput {
  const [hour, minute] = reminder.time_of_day.split(':').map(Number);
  const channelId = Platform.OS === 'android' ? CHANNEL_ID : undefined;
  if (reminder.day_of_week) {
    return {
      type: Notifications.SchedulableTriggerInputTypes.WEEKLY,
      weekday: notificationWeekday(reminder.day_of_week),
      hour,
      minute,
      channelId,
    };
  }
  return { type: Notifications.SchedulableTriggerInputTypes.DAILY, hour, minute, channelId };
}

const TITLES: Record<ReminderInput['message_type'], string> = {
  training_reminder: 'Training',
  meal_reminder: 'Meal',
};

/**
 * Replaces the phone's scheduled reminders with the enabled ones (FR-P9, D11: local
 * notifications, so they fire offline). Returns how many were scheduled; nothing without permission.
 */
export async function scheduleReminders(reminders: ReminderInput[]): Promise<number> {
  await Notifications.cancelAllScheduledNotificationsAsync();
  if ((await getPermission()) !== 'granted') {
    return 0;
  }
  if (Platform.OS === 'android') {
    await Notifications.setNotificationChannelAsync(CHANNEL_ID, {
      name: 'Reminders',
      // Re-exported by expo-notifications with export *, which the import plugin does not follow
      // eslint-disable-next-line import/namespace
      importance: Notifications.AndroidImportance.HIGH,
    });
  }
  const enabled = reminders.filter((reminder) => reminder.is_enabled !== false);
  for (const reminder of enabled) {
    await Notifications.scheduleNotificationAsync({
      content: { title: TITLES[reminder.message_type], body: reminder.message },
      trigger: triggerOf(reminder),
    });
  }
  return enabled.length;
}
