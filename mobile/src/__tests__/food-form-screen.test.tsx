import { fireEvent, screen } from '@testing-library/react-native';

import { ApiError } from '@/api/errors';
import FoodFormScreen from '@/app/food-form';
import type { FoodItem } from '@/diet/diet-api';
import { renderWithTheme } from '@/test-utils';

const mockBack = jest.fn();
let mockParams: { id?: string } = {};
jest.mock('expo-router', () => ({
  router: { back: () => mockBack() },
  useLocalSearchParams: () => mockParams,
}));

const mockGetFood = jest.fn();
jest.mock('@/diet/diet-api', () => ({
  ...jest.requireActual('@/diet/diet-api'),
  getFood: (...args: unknown[]) => mockGetFood(...args),
}));
const mockCreate = jest.fn();
const mockUpdate = jest.fn();
const mockDelete = jest.fn();
const mockAllergens = jest.fn();
jest.mock('@/foods/own-food', () => ({
  ...jest.requireActual('@/foods/own-food'),
  createOwnFood: (...args: unknown[]) => mockCreate(...args),
  updateOwnFood: (...args: unknown[]) => mockUpdate(...args),
  deleteOwnFood: (...args: unknown[]) => mockDelete(...args),
  getAllergens: () => mockAllergens(),
}));

const bar = {
  id: 9,
  name: 'Protein bar',
  cals_per_100g: 500,
  protein_per_100g: 20,
  fat_per_100g: 18,
  carbs_per_100g: 60,
  default_portion_g: 50,
  is_vegetarian: true,
  is_vegan: false,
  allergen_ids: [2],
  is_custom: true,
} as FoodItem;

const press = (name: string) => fireEvent.press(screen.getByRole('button', { name }));
const type = (label: string, value: string) => fireEvent.changeText(screen.getByLabelText(label), value);

describe('FoodFormScreen (M-27, FR-P13)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockParams = {};
    mockAllergens.mockResolvedValue([
      { id: 1, name: 'Gluten', description: '' },
      { id: 2, name: 'Milk', description: '' },
    ]);
    mockCreate.mockResolvedValue(bar);
    mockUpdate.mockResolvedValue(bar);
    mockDelete.mockResolvedValue(undefined);
  });

  it('adds a food from per-serving label values, stored per 100 g (13.4)', async () => {
    await renderWithTheme(<FoodFormScreen />);
    await type('Name', 'Protein bar');
    await fireEvent.press(await screen.findByRole('radio', { name: 'Per serving' }));
    await type('Serving size', '50');
    await type('Calories per serving', '250');
    await type('Protein per serving', '10');
    await type('Fat per serving', '9');
    await type('Carbs per serving', '30');
    expect(screen.getByText('Saved per 100 g: 500 kcal · protein 20 g · fat 18 g · carbs 60 g')).toBeOnTheScreen();

    // Vegan brings vegetarian with it
    await fireEvent.press(screen.getByRole('checkbox', { name: 'Vegan' }));
    expect(screen.getByRole('checkbox', { name: 'Vegetarian' })).toBeChecked();
    await fireEvent.press(screen.getByRole('checkbox', { name: 'Gluten' }));
    await press('Add food');

    expect(mockCreate).toHaveBeenCalledWith({
      name: 'Protein bar',
      cals_per_100g: 500,
      protein_per_100g: 20,
      fat_per_100g: 18,
      carbs_per_100g: 60,
      serving_g: 50,
      is_vegetarian: true,
      is_vegan: true,
      allergen_ids: [1],
    });
    expect(mockBack).toHaveBeenCalled();
  });

  it('checks the values per 100 g before sending', async () => {
    await renderWithTheme(<FoodFormScreen />);
    await type('Name', 'Oil');
    await type('Calories per 100 g', '950');
    await type('Protein per 100 g', '0');
    await type('Fat per 100 g', '101');
    await type('Carbs per 100 g', '0');
    await press('Add food');

    expect(screen.getByText('That is 950 kcal per 100 g; at most 900.')).toBeOnTheScreen();
    expect(screen.getByText('That is 101 g; at most 100 g.')).toBeOnTheScreen();
    expect(mockCreate).not.toHaveBeenCalled();
  });

  it('shows a name the user already has', async () => {
    mockCreate.mockRejectedValue(
      new ApiError(409, 'conflict', 'Taken', [{ field: 'body.name', code: 'duplicate', message: 'x' }]),
    );
    await renderWithTheme(<FoodFormScreen />);
    await type('Name', 'Protein bar');
    for (const label of ['Calories', 'Protein', 'Fat', 'Carbs']) await type(`${label} per 100 g`, '10');
    await press('Add food');
    expect(await screen.findByText('You already have a food with this name.')).toBeOnTheScreen();
  });

  it('changes an own food per 100 g', async () => {
    mockParams = { id: '9' };
    mockGetFood.mockResolvedValue(bar);
    await renderWithTheme(<FoodFormScreen />);
    expect(await screen.findByLabelText('Name')).toHaveDisplayValue('Protein bar');
    expect(screen.getByLabelText('Usual portion (optional)')).toHaveDisplayValue('50');
    expect(screen.getByLabelText('Calories per 100 g')).toHaveDisplayValue('500');
    expect(screen.getByRole('checkbox', { name: 'Milk' })).toBeChecked();

    await type('Calories per 100 g', '480');
    await press('Save changes');
    expect(mockUpdate).toHaveBeenCalledWith(9, expect.objectContaining({ cals_per_100g: 480, serving_g: 50 }));
    expect(mockBack).toHaveBeenCalled();
  });

  it('deletes an own food after asking', async () => {
    mockParams = { id: '9' };
    mockGetFood.mockResolvedValue(bar);
    await renderWithTheme(<FoodFormScreen />);
    await screen.findByLabelText('Name');
    await press('Delete food');
    expect(screen.getByText('Delete Protein bar?')).toBeOnTheScreen();
    expect(screen.getByText('Your logs and plan meals with it keep its name and values.')).toBeOnTheScreen();
    await press('Delete');
    expect(mockDelete).toHaveBeenCalledWith(9);
  });

  it('does not open a database food', async () => {
    mockParams = { id: '3' };
    mockGetFood.mockResolvedValue({ ...bar, id: 3, is_custom: false });
    await renderWithTheme(<FoodFormScreen />);
    expect(await screen.findByText('Only your own foods can be changed.')).toBeOnTheScreen();
  });
});
