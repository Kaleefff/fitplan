import { Stack, ThemeProvider } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';

import { useSession, SessionProvider } from '@/auth/session';
import { ConnectionProblem } from '@/components/connection-problem';
import { useAppTheme } from '@/hooks/use-app-theme';
import { OfflineSync } from '@/offline/offline-sync';
import { ReminderSync } from '@/reminders/reminder-sync';
import { navigationTheme } from '@/theme/navigation-theme';
import { AppThemeProvider } from '@/theme/theme-provider';

// Keep the splash screen until the theme is read and the stored session is checked
SplashScreen.preventAutoHideAsync();

export default function RootLayout() {
  return (
    <AppThemeProvider>
      <SessionProvider>
        <RootNavigator />
      </SessionProvider>
    </AppThemeProvider>
  );
}

function RootNavigator() {
  const { scheme, colors } = useAppTheme();
  const { status, user } = useSession();

  useEffect(() => {
    if (status !== 'restoring') {
      SplashScreen.hideAsync();
    }
  }, [status]);

  if (status === 'restoring') {
    return null;
  }

  // First screen of the current state; a group that closes sends the user here
  const startScreen = status === 'signedOut' ? '/sign-in' : status === 'needsProfile' ? '/onboarding' : '/';

  return (
    <ThemeProvider value={navigationTheme(scheme, colors)}>
      <StatusBar style={scheme === 'dark' ? 'light' : 'dark'} />
      {status === 'signedIn' ? <ReminderSync userId={user?.id ?? null} /> : null}
      {status === 'signedIn' ? <OfflineSync /> : null}
      {status === 'unreachable' ? (
        <ConnectionProblem />
      ) : (
        // Auth guard (M-03): each group exists only in its state. redirectTo names the start
        // screen of the new state; without it the router falls back to "/", which a signed-out
        // user has no screen for ("Unmatched Route" after signing out)
        <Stack>
          <Stack.Protected guard={status === 'signedOut'} redirectTo={startScreen}>
            <Stack.Screen name="(auth)" options={{ headerShown: false }} />
          </Stack.Protected>
          <Stack.Protected guard={status === 'needsProfile'} redirectTo={startScreen}>
            <Stack.Screen name="onboarding" options={{ title: 'Set Up Your Profile' }} />
          </Stack.Protected>
          <Stack.Protected guard={status === 'signedIn'} redirectTo={startScreen}>
            {/* The tabs draw their own header */}
            <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
            <Stack.Screen name="settings" options={{ title: 'Settings' }} />
            <Stack.Screen name="exercise/[id]" options={{ title: 'Exercise' }} />
            <Stack.Screen name="edit-profile" options={{ title: 'Edit Profile' }} />
            <Stack.Screen name="workout" options={{ title: 'Workout' }} />
            <Stack.Screen name="excluded-foods" options={{ title: 'Excluded Foods' }} />
            <Stack.Screen name="food-log" options={{ title: 'Food Log' }} />
            <Stack.Screen name="log-meal" options={{ title: 'Log a Meal' }} />
            <Stack.Screen name="body-metrics" options={{ title: 'Body Metrics' }} />
            <Stack.Screen name="reports" options={{ title: 'Reports' }} />
            <Stack.Screen name="report/[id]" options={{ title: 'Report' }} />
            <Stack.Screen name="change-email" options={{ title: 'Change Email' }} />
            <Stack.Screen name="change-password" options={{ title: 'Change Password' }} />
            <Stack.Screen name="delete-account" options={{ title: 'Delete Account' }} />
            <Stack.Screen name="exercises" options={{ title: 'Exercise Library' }} />
            <Stack.Screen name="exercise-form" options={{ title: 'My Exercise' }} />
            <Stack.Screen name="reminders" options={{ title: 'Reminders' }} />
            <Stack.Screen name="foods" options={{ title: 'Food Database' }} />
            <Stack.Screen name="plan-builder" options={{ title: 'Build Your Plan' }} />
            <Stack.Screen name="plan-session" options={{ title: 'Training Day' }} />
            <Stack.Screen name="diet-targets" options={{ title: 'Your Own Targets' }} />
            <Stack.Screen name="diet-day" options={{ title: 'Meals of the Day' }} />
            <Stack.Screen name="food-form" options={{ title: 'Your Own Food' }} />
          </Stack.Protected>
          {/* The mailed reset link (M-05) opens it in every state */}
          <Stack.Screen name="reset-password" options={{ title: 'New Password' }} />
        </Stack>
      )}
    </ThemeProvider>
  );
}
