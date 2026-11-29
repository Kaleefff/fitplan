import { useEffect } from 'react';

import { getPermission, scheduleReminders } from '@/reminders/notifications';
import { getReminders } from '@/reminders/reminders-api';

/**
 * After sign-in the saved reminders are scheduled on this phone (a new phone, a reinstall, or
 * changes made on another device). It never asks for permission; the Reminders screen does.
 */
export function ReminderSync({ userId }: { userId: number | null }) {
  useEffect(() => {
    let current = true;
    (async () => {
      if ((await getPermission()) !== 'granted') return;
      const reminders = await getReminders();
      if (current) await scheduleReminders(reminders);
    })().catch(() => undefined);
    return () => {
      current = false;
    };
  }, [userId]);
  return null;
}
