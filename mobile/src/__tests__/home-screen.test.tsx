import { fireEvent, screen } from '@testing-library/react-native';
import { router } from 'expo-router';
import { useEffect } from 'react';

import HomeScreen from '@/app/(tabs)/index';
import { renderWithTheme } from '@/test-utils';

const mockUseEffect = useEffect;
jest.mock('expo-router', () => ({
  router: { push: jest.fn() },
  useFocusEffect: (effect: () => void) => mockUseEffect(effect, []),
}));
const mockGetActiveDiet = jest.fn();
jest.mock('@/diet/diet-api', () => ({
  ...jest.requireActual('@/diet/diet-api'),
  getActiveDietPlan: () => mockGetActiveDiet(),
}));
let mockUser: { name: string } | null = { name: 'Ola' };
jest.mock('@/auth/session', () => ({
  useSession: () => ({
    user: mockUser,
    profile: {
      age: 25,
      sex: 'male',
      current_weight: 80,
      height: 180,
      activity_level_pal: 1.55,
      goal: 'muscle_gain',
      target_value: null,
      experience_level: 'beginner',
      equipment: 'gym',
      tdee: 2798,
      profile_update: '2026-10-26T12:00:00Z',
    },
  }),
}));
// algorithms.md section 2, first vector
jest.mock('@/api/client', () => ({
  api: {
    GET: async () => ({
      data: { goal: 'muscle_gain', bmr: 1805, tdee: 2798, target_kcal: 3078, protein_g: 144, fat_g: 85.5, carbs_g: 433.1 },
      response: { ok: true, status: 200 },
    }),
  },
  unwrap: async (call: Promise<{ data: unknown }>) => (await call).data,
}));

describe('HomeScreen', () => {
  beforeEach(() => {
    mockUser = { name: 'Ola' };
    mockGetActiveDiet.mockResolvedValue(null);
  });

  it('greets without a name while the backend does not serve GET /users/me', async () => {
    mockUser = null;
    await renderWithTheme(<HomeScreen />);
    expect(screen.getByText('Welcome back!')).toBeOnTheScreen();
    expect(await screen.findByText('3078')).toBeOnTheScreen();
  });

  it('shows the user, the profile tiles and the daily target', async () => {
    await renderWithTheme(<HomeScreen />);
    expect(screen.getByText('Welcome back, Ola!')).toBeOnTheScreen();
    expect(screen.getByLabelText('Current weight: 80 kg')).toBeOnTheScreen();
    expect(screen.getByLabelText('Goal: Muscle gain')).toBeOnTheScreen();
    expect(screen.getByLabelText('Training level: Beginner')).toBeOnTheScreen();
    expect(screen.getByText('Activity level')).toBeOnTheScreen();
    expect(screen.getByText('PAL 1.55')).toBeOnTheScreen();
    expect(await screen.findByText('3078')).toBeOnTheScreen();
    expect(screen.getByLabelText('Protein 144 grams')).toBeOnTheScreen();
  });

  it('shows the targets of an own active diet plan, as the food log counts them (FR-P12)', async () => {
    mockGetActiveDiet.mockResolvedValue({
      name: 'Cut',
      source: 'custom',
      daily_cal_goal: 2100,
      protein_goal: 160,
      fat_goal: 60,
      carbs_goal: 230,
    });
    await renderWithTheme(<HomeScreen />);
    expect(await screen.findByText('2100')).toBeOnTheScreen();
    expect(screen.getByText(/Your own targets, from Cut/)).toBeOnTheScreen();
    expect(screen.getByLabelText('Protein 160 grams')).toBeOnTheScreen();
    expect(screen.queryByText('3078')).not.toBeOnTheScreen();
  });

  it('keeps the profile targets when the active diet plan was generated', async () => {
    mockGetActiveDiet.mockResolvedValue({ name: 'Gen', source: 'generated', daily_cal_goal: 3078 });
    await renderWithTheme(<HomeScreen />);
    expect(await screen.findByText('3078')).toBeOnTheScreen();
    expect(screen.queryByText(/Your own targets/)).not.toBeOnTheScreen();
  });

  it('explains PAL from the button next to the activity level', async () => {
    await renderWithTheme(<HomeScreen />);
    expect(screen.queryByText('How is it measured?')).not.toBeOnTheScreen();

    await fireEvent.press(screen.getByRole('button', { name: 'What is PAL?' }));
    expect(screen.getByText('How is it measured?')).toBeOnTheScreen();
    expect(screen.getByText('Moderate (PAL 1.55)')).toBeOnTheScreen();
    expect(screen.getByText('Moderate exercise 3–5 days a week')).toBeOnTheScreen();

    await fireEvent.press(screen.getByRole('button', { name: 'Got it' }));
    expect(screen.queryByText('How is it measured?')).not.toBeOnTheScreen();
  });

  it('opens every module from its Quick Actions tile (M-07 Done)', async () => {
    await renderWithTheme(<HomeScreen />);
    const tiles = [
      ['Training Plan', '/training'],
      ['Diet Plan', '/diet'],
      ['AI Food Scanner', '/scan'],
      ['Analytics', '/stats'],
    ];
    for (const [title, href] of tiles) {
      await fireEvent.press(screen.getByRole('button', { name: new RegExp(`^${title}\\.`) }));
      expect(router.push).toHaveBeenLastCalledWith(href);
    }
  });
});
