/// <reference types="node" />
import AsyncStorage from '@react-native-async-storage/async-storage';
import { screen } from '@testing-library/react-native';
import { readdirSync, readFileSync, statSync } from 'fs';
import { join } from 'path';
import type { ComponentType } from 'react';
import { StyleSheet } from 'react-native';

import { renderWithTheme } from '@/test-utils';
import { darkColors, lightColors, type ThemeColors } from '@/theme/tokens';

// Every screen of the app renders in both themes (M-23, NFR-UX): each colour on screen comes
// from the palette of the active theme, so nothing of the light theme shows in the dark one.

jest.mock('expo-router', () => {
  const { useEffect: mockUseEffect } = jest.requireActual('react');
  return {
    router: { push: jest.fn(), replace: jest.fn(), back: jest.fn() },
    useLocalSearchParams: () => ({ id: '1' }),
    useFocusEffect: (effect: () => void) => mockUseEffect(effect, []),
    usePreventRemove: jest.fn(),
  };
});
jest.mock('expo-crypto', () => ({ randomUUID: () => '1b4e28ba-2fa1-11d2-883f-0016d3cca427' }));
jest.mock('expo-notifications', () => ({
  setNotificationHandler: jest.fn(),
  getPermissionsAsync: () => Promise.resolve({ granted: false, canAskAgain: true }),
  cancelAllScheduledNotificationsAsync: () => Promise.resolve(),
  SchedulableTriggerInputTypes: { DAILY: 'daily', WEEKLY: 'weekly' },
  AndroidImportance: { HIGH: 4 },
}));
jest.mock('@/auth/session', () => ({
  useSession: () => ({
    status: 'signedIn',
    user: { id: 1, name: 'Ola', surname: 'Nowak', email: 'ola@example.com' },
    profile: {
      age: 30,
      sex: 'female',
      current_weight: 65,
      height: 168,
      activity_level_pal: 1.55,
      goal: 'maintenance',
      experience_level: 'beginner',
      equipment: 'home',
      target_value: 62,
      profile_update: '2026-11-10T10:00:00Z',
    },
    signOut: jest.fn(),
    completeProfile: jest.fn(),
    changeEmail: jest.fn(),
    changePassword: jest.fn(),
    deleteAccount: jest.fn(),
  }),
}));

const today = new Date().toLocaleDateString('sv-SE');
const log = {
  id: 1,
  client_uuid: '1b4e28ba-2fa1-11d2-883f-0016d3cca427',
  log_date: today,
  meal_type: 'lunch',
  planned_meal_id: 3,
  actual_cals: 600,
  actual_protein: 40,
  actual_fat: 20,
  actual_carbs: 60,
  hunger_level_before: 6,
  hunger_level_after: 2,
  logged_at: `${today}T12:00:00Z`,
  items: [{ food_item_id: 1, name: 'Rice', grams: 150 }],
  custom_items: [],
};
const exercise = {
  id: 1,
  name: 'Band rotation',
  difficulty_level: 'beginner',
  equipment: 'home',
  is_compound: false,
  is_bodyweight: true,
  description: 'From the physio.',
  instruction: 'Hold the band. Rotate out.',
  is_custom: true,
  muscle_groups: [{ muscle_group_id: 1, group_name: 'shoulders', is_primary: true }],
};
const food = {
  id: 1,
  name: 'Rice',
  cals_per_100g: 130,
  protein_per_100g: 2.7,
  fat_per_100g: 0.3,
  carbs_per_100g: 28,
  diet_role: 'carb',
  suitable_meal_types: ['lunch'],
  is_vegetarian: true,
  is_vegan: true,
  default_portion_g: 150,
  min_portion_g: 50,
  max_portion_g: 300,
  portion_step_g: 10,
  category_ids: [1],
  allergen_ids: [],
};
const report = {
  id: 1,
  report_type: 'weekly',
  report_period_start: '2026-11-09',
  report_period_end: '2026-11-15',
  weight_difference: -0.5,
  training_volume: 9000,
  training_sessions_completed: 3,
  training_sessions_planned: 3,
  workout_compliance_pct: 100,
  diet_compliance_pct: 70,
  avg_cals_daily: 2300,
  key_lifts: [{ exercise_id: 1, exercise_name: 'Squat', first_e1rm: 80, best_e1rm: 85 }],
  estimated_goal_completion_date: '2027-01-20',
  irregular_data: true,
  is_auto: false,
  generated_at: '2026-11-16T08:00:00Z',
};
const macros = { kcal: 600, protein: 40, fat: 20, carbs: 60 };

const mockAnswers: Record<string, unknown> = {
  '/nutrition/daily-summary': {
    date: today,
    targets: { kcal: 2400, protein: 120, fat: 70, carbs: 300 },
    totals: macros,
    remaining: { kcal: 1800, protein: 80, fat: 50, carbs: 240 },
    avg_hunger_before: 6,
    avg_hunger_after: 2,
    logs: [log],
  },
  '/nutrition/suggestions': {
    status: 'ok',
    remaining: macros,
    suggestions: [{ kind: 'food', food_item_id: 1, meal_id: null, name: 'Rice', grams: 150, nutrition: macros }],
  },
  '/diet-plans/active': null,
  '/body-metrics': [
    { id: 2, client_uuid: null, measured_on: '2026-11-12', weight: 80, waist: 82, recorded_at: '2026-11-12T07:00:00Z' },
    { id: 1, client_uuid: null, measured_on: '2026-11-05', weight: 81, recorded_at: '2026-11-05T07:00:00Z' },
  ],
  '/reports': { items: [report], total: 1, limit: 20, offset: 0 },
  '/reports/{report_id}': report,
  '/reminders': [
    {
      id: 1,
      message_type: 'training_reminder',
      day_of_week: 1,
      time_of_day: '17:00:00',
      message: 'Workout',
      is_enabled: true,
    },
  ],
  '/exercises': { items: [exercise], total: 1, limit: 20, offset: 0 },
  '/exercises/{exercise_id}': exercise,
  '/foods': { items: [food], total: 1, limit: 20, offset: 0 },
  '/muscle-groups': [{ id: 1, group_name: 'shoulders', description: '' }],
  '/food-categories': [{ id: 1, category_name: 'Grains', description: '' }],
};

jest.mock('@/api/client', () => {
  const answer = (path: string) =>
    path in mockAnswers
      ? Promise.resolve({ data: mockAnswers[path], response: { ok: true } })
      : Promise.resolve({
          error: { code: 'not_found', message: 'Not found' },
          response: { ok: false, status: 404, headers: new Headers() },
        });
  return {
    ...jest.requireActual('@/api/client'),
    api: { GET: answer, POST: answer, PUT: answer, PATCH: answer, DELETE: answer },
  };
});

/* eslint-disable @typescript-eslint/no-require-imports -- screens load after the mocks above */
const SCREENS: [string, () => ComponentType][] = [
  ['Food log', () => require('@/app/food-log').default],
  ['Log a meal', () => require('@/app/log-meal').default],
  ['Body metrics', () => require('@/app/body-metrics').default],
  ['Reports', () => require('@/app/reports').default],
  ['Report', () => require('@/app/report/[id]').default],
  ['Reminders', () => require('@/app/reminders').default],
  ['Exercise library', () => require('@/app/exercises').default],
  ['Exercise', () => require('@/app/exercise/[id]').default],
  ['My exercise form', () => require('@/app/exercise-form').default],
  ['Food database', () => require('@/app/foods').default],
  ['Settings', () => require('@/app/settings').default],
  ['Change email', () => require('@/app/change-email').default],
  ['Change password', () => require('@/app/change-password').default],
  ['Delete account', () => require('@/app/delete-account').default],
  ['Forgot password', () => require('@/app/(auth)/forgot-password').default],
  ['New password', () => require('@/app/reset-password').default],
  ['Home', () => require('@/app/(tabs)/index').default],
  ['Training', () => require('@/app/(tabs)/training').default],
  ['Diet', () => require('@/app/(tabs)/diet').default],
  ['Scan', () => require('@/app/(tabs)/scan').default],
  ['Stats', () => require('@/app/(tabs)/stats').default],
  ['Sign in', () => require('@/app/(auth)/sign-in').default],
  ['Sign up', () => require('@/app/(auth)/sign-up').default],
  ['Excluded foods', () => require('@/app/excluded-foods').default],
  ['Workout', () => require('@/app/workout').default],
  ['Onboarding', () => require('@/app/onboarding').default],
  ['Edit profile', () => require('@/app/edit-profile').default],
];
/* eslint-enable @typescript-eslint/no-require-imports */

// The scrim of a dialog darkens whatever is below it, in both themes
const SHARED = new Set(['transparent', 'rgba(0, 0, 0, 0.5)']);

type Node = { type: string; props: Record<string, unknown>; children: (Node | string)[] | null };

/** Every colour of the rendered tree: style colours, borders, backgrounds and icon colours */
function coloursOf(node: Node | Node[] | null, found = new Set<string>()): Set<string> {
  if (!node) return found;
  if (Array.isArray(node)) {
    node.forEach((child) => coloursOf(child, found));
    return found;
  }
  const style = StyleSheet.flatten(node.props.style as never) as Record<string, unknown> | undefined;
  for (const [key, value] of Object.entries(style ?? {})) {
    if (/color$/i.test(key) && typeof value === 'string') found.add(value);
  }
  for (const key of ['color', 'placeholderTextColor', 'fill', 'stroke']) {
    const value = node.props[key];
    if (typeof value === 'string' && value !== 'none') found.add(value);
  }
  for (const child of node.children ?? []) {
    if (typeof child !== 'string') coloursOf(child, found);
  }
  return found;
}

describe.each([
  ['dark', darkColors],
  ['light', lightColors],
] as [string, ThemeColors][])('every screen in the %s theme (M-23)', (theme, palette) => {
  const allowed = new Set([...Object.values(palette), ...SHARED]);

  beforeEach(async () => {
    await AsyncStorage.setItem('theme.preference', theme);
  });

  it.each(SCREENS)('%s uses only the colours of the theme', async (_name, load) => {
    const ScreenUnderTest = load();
    await renderWithTheme(<ScreenUnderTest />);
    // Let the screen finish loading
    await screen.findByTestId('theme-ready');
    await new Promise((resolve) => setTimeout(resolve, 350));

    const colours = [...coloursOf(screen.toJSON() as Node | Node[] | null)];
    expect(colours.filter((colour) => !allowed.has(colour))).toEqual([]);
    expect(colours).toContain(palette.background);
  });
});

describe('colour tokens (M-23, NFR-UX)', () => {
  const luminance = (hex: string) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    const lin = (v: number) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  };
  const contrast = (a: string, b: string) => {
    const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (high + 0.05) / (low + 0.05);
  };
  // Tokens used for text: 4.5:1 on the surface and the background of both themes (WCAG AA)
  const TEXT = ['text', 'textMuted', 'primary', 'danger', 'kcal', 'protein', 'carbs', 'fat'] as const;

  it.each([
    ['light', lightColors],
    ['dark', darkColors],
  ] as [string, ThemeColors][])('text tokens are readable in the %s theme', (_theme, palette) => {
    for (const token of TEXT) {
      for (const ground of [palette.surface, palette.background]) {
        expect(contrast(palette[token], ground)).toBeGreaterThanOrEqual(4.5);
      }
    }
    expect(contrast(palette.onPrimary, palette.primary)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(palette.onPrimary, palette.danger)).toBeGreaterThanOrEqual(4.5);
  });

  it.each([
    ['light', lightColors],
    ['dark', darkColors],
  ] as [string, ThemeColors][])('control outlines stand out in the %s theme (WCAG 1.4.11)', (_theme, palette) => {
    for (const ground of [palette.surface, palette.background, palette.surfaceAlt]) {
      expect(contrast(palette.outline, ground)).toBeGreaterThanOrEqual(3);
    }
  });

  it('screens and components take colours from the theme, never as literals', () => {
    const files: string[] = [];
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir)) {
        const path = join(dir, entry);
        if (statSync(path).isDirectory()) {
          if (entry !== '__tests__') walk(path);
        } else if (/\.tsx?$/.test(entry) && !/schema\.d\.ts$|tokens\.ts$/.test(entry)) {
          files.push(path);
        }
      }
    };
    walk(join(__dirname, '..'));
    const literals = files.flatMap((path) =>
      (readFileSync(path, 'utf8').match(/['"`](#[0-9a-f]{3,8}|rgba?\([^)]*\)|white|black)['"`]/gi) ?? [])
        .filter((match) => !match.includes('rgba(0, 0, 0, 0.5)'))
        .map((match) => `${path.replace(/.*src[\\/]/, '')}: ${match}`),
    );
    expect(literals).toEqual([]);
  });
});
