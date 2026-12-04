import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import DietTargetsScreen from '@/app/diet-targets';
import type { DietPlan } from '@/diet/diet-api';
import type { TargetsState } from '@/hooks/use-nutrition-targets';
import { renderWithTheme } from '@/test-utils';

const mockBack = jest.fn();
let mockParams: { planId?: string } = {};
jest.mock('expo-router', () => ({
  router: { back: () => mockBack() },
  useLocalSearchParams: () => mockParams,
}));
let mockSex = 'male';
jest.mock('@/auth/session', () => ({
  useSession: () => ({ profile: { sex: mockSex, goal: 'muscle_gain', profile_update: '2026-12-01T10:00:00Z' } }),
}));
// algorithms.md section 2, first vector
let mockTargets: TargetsState = {
  status: 'ready',
  targets: {
    goal: 'muscle_gain',
    bmr: 1805,
    tdee: 2798,
    target_kcal: 3078,
    protein_g: 144,
    fat_g: 85.5,
    carbs_g: 433.1,
  },
};
jest.mock('@/hooks/use-nutrition-targets', () => ({
  useNutritionTargets: () => ({ state: mockTargets, retry: jest.fn() }),
}));

const mockCreate = jest.fn();
const mockUpdate = jest.fn();
const mockGetPlan = jest.fn();
const mockGetDraft = jest.fn();
jest.mock('@/diet/diet-api', () => ({
  ...jest.requireActual('@/diet/diet-api'),
  createOwnDietPlan: (...args: unknown[]) => mockCreate(...args),
  updateDietPlan: (...args: unknown[]) => mockUpdate(...args),
  getDietPlan: (...args: unknown[]) => mockGetPlan(...args),
  getDraftDietPlan: () => mockGetDraft(),
}));

const plan: DietPlan = {
  id: 9,
  name: 'Custom diet, 2500 kcal',
  source: 'custom',
  warnings: [],
  goal: 'muscle_gain',
  diet_type: 'vegetarian',
  meals_per_day: 4,
  generated_at: '2026-12-01T10:00:00Z',
  start_date: null,
  end_date: null,
  daily_cal_goal: 2500,
  protein_goal: 144,
  fat_goal: 69.4,
  carbs_goal: 324.8,
  status: 'draft',
  dietary_restrictions: null,
  meals: [],
};

const press = (name: string) => fireEvent.press(screen.getByRole('button', { name }));

describe('DietTargetsScreen (M-26, FR-P12)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams = {};
    mockSex = 'male';
    mockTargets = {
      status: 'ready',
      targets: {
        goal: 'muscle_gain',
        bmr: 1805,
        tdee: 2798,
        target_kcal: 3078,
        protein_g: 144,
        fat_g: 85.5,
        carbs_g: 433.1,
      },
    };
    mockGetDraft.mockResolvedValue(null);
    mockCreate.mockResolvedValue(plan);
    mockUpdate.mockResolvedValue(plan);
  });

  it('starts at the app’s target and saves a draft the server splits', async () => {
    await renderWithTheme(<DietTargetsScreen />);
    const kcal = await screen.findByLabelText('Calories a day');
    expect(kcal).toHaveDisplayValue('3078');
    expect(screen.getByText(/Your energy need \(TDEE\) is 2798 kcal/)).toBeOnTheScreen();

    await fireEvent.changeText(kcal, '2500');
    await fireEvent.press(screen.getByRole('radio', { name: '4' }));
    await fireEvent.press(screen.getByRole('radio', { name: 'Vegan' }));
    await press('Save as draft');

    // No goal on this screen: the server takes the goal of the profile
    expect(screen.queryByRole('radio', { name: 'Muscle gain' })).not.toBeOnTheScreen();
    expect(mockCreate).toHaveBeenCalledWith({
      daily_cal_goal: 2500,
      meals_per_day: 4,
      diet_type: 'vegan',
      meals: [],
    });
    expect(mockBack).toHaveBeenCalled();
  });

  it('checks own macros against the calories before sending', async () => {
    await renderWithTheme(<DietTargetsScreen />);
    await fireEvent.changeText(await screen.findByLabelText('Calories a day'), '2500');
    await fireEvent.press(screen.getByRole('radio', { name: 'Set them myself' }));
    await fireEvent.changeText(screen.getByLabelText('Protein'), '100');
    await fireEvent.changeText(screen.getByLabelText('Fat'), '50');
    await fireEvent.changeText(screen.getByLabelText('Carbs'), '100');
    expect(screen.getByText(/These give 1250 kcal/)).toBeOnTheScreen();
    await press('Save as draft');
    expect(screen.getByText(/These macros give 1250 kcal/)).toBeOnTheScreen();
    expect(mockCreate).not.toHaveBeenCalled();

    await fireEvent.changeText(screen.getByLabelText('Carbs'), '324.8');
    await fireEvent.changeText(screen.getByLabelText('Protein'), '144');
    await fireEvent.changeText(screen.getByLabelText('Fat'), '69.4');
    await press('Save as draft');
    expect(mockCreate).toHaveBeenCalledWith(
      expect.objectContaining({ daily_cal_goal: 2500, protein_goal: 144, fat_goal: 69.4, carbs_goal: 324.8 }),
    );
  });

  it('warns below the recommended minimum of the sex but still saves', async () => {
    await renderWithTheme(<DietTargetsScreen />);
    await fireEvent.changeText(await screen.findByLabelText('Calories a day'), '1400');
    expect(
      screen.getByLabelText(
        'Warning: This is below the recommended minimum of 1500 kcal a day. You can still save it.',
      ),
    ).toBeOnTheScreen();
    await press('Save as draft');
    expect(mockCreate).toHaveBeenCalled();
  });

  it('asks before an own draft is replaced', async () => {
    mockGetDraft.mockResolvedValue({ ...plan, id: 4 });
    await renderWithTheme(<DietTargetsScreen />);
    expect(await screen.findByText('Saving replaces the draft you have not accepted yet.')).toBeOnTheScreen();
    await press('Save as draft');
    expect(screen.getByText('Replace your unsaved custom plan?')).toBeOnTheScreen();
    expect(mockCreate).not.toHaveBeenCalled();
    await press('Replace it');
    expect(mockCreate).toHaveBeenCalled();
  });

  it('edits the targets of a plan with only what changed (FR-P16)', async () => {
    mockParams = { planId: '9' };
    mockGetPlan.mockResolvedValue(plan);
    await renderWithTheme(<DietTargetsScreen />);
    expect(await screen.findByLabelText('Plan name')).toHaveDisplayValue('Custom diet, 2500 kcal');
    expect(screen.getByText(/Vegetarian · 4 meals a day/)).toBeOnTheScreen();
    expect(screen.queryByRole('radio', { name: '4' })).not.toBeOnTheScreen();

    await fireEvent.changeText(screen.getByLabelText('Plan name'), 'Winter');
    await press('Save changes');
    expect(mockUpdate).toHaveBeenCalledWith(9, { name: 'Winter' });
    expect(mockBack).toHaveBeenCalled();
  });

  it('sends the calories alone when the app splits the macros again', async () => {
    mockParams = { planId: '9' };
    mockGetPlan.mockResolvedValue(plan);
    await renderWithTheme(<DietTargetsScreen />);
    await fireEvent.press(await screen.findByRole('radio', { name: 'Let the app split them' }));
    expect(screen.getByText(/the goal of your profile \(muscle gain\)/)).toBeOnTheScreen();
    await fireEvent.changeText(screen.getByLabelText('Calories a day'), '2200');
    await press('Save changes');
    expect(mockUpdate).toHaveBeenCalledWith(9, { daily_cal_goal: 2200 });
  });

  it('explains a plan that has ended', async () => {
    mockParams = { planId: '9' };
    mockGetPlan.mockResolvedValue({ ...plan, status: 'archived' });
    await renderWithTheme(<DietTargetsScreen />);
    expect(await screen.findByText('This plan has ended, so it can no longer be changed.')).toBeOnTheScreen();
  });

  it('shows the server’s field errors', async () => {
    mockCreate.mockRejectedValue(
      new ApiError(422, 'validation_error', 'Invalid', [
        { field: 'body.daily_cal_goal', code: 'invalid_value', message: 'Must be at most 6000' },
      ]),
    );
    await renderWithTheme(<DietTargetsScreen />);
    await screen.findByLabelText('Calories a day');
    await press('Save as draft');
    expect(await screen.findByText('Must be at most 6000')).toBeOnTheScreen();
    expect(screen.getByText('Check the marked fields.')).toBeOnTheScreen();
  });
});
