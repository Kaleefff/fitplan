import { ApiError } from '@/api/errors';
import type { FoodItem } from '@/diet/diet-api';
import {
  checkOneOff,
  checkOwnFood,
  createOwnFood,
  deleteOwnFood,
  EMPTY_FOOD_FORM,
  EMPTY_ONE_OFF,
  foodToForm,
  ownFoodSaveError,
  perHundred,
  roundHalfUp2,
  toCustomItemInput,
  updateOwnFood,
  type OwnFoodForm,
} from '@/foods/own-food';

const mockPost = jest.fn();
const mockPatch = jest.fn();
const mockDelete = jest.fn();
jest.mock('@/api/client', () => ({
  api: {
    POST: (...args: unknown[]) => mockPost(...args),
    PATCH: (...args: unknown[]) => mockPatch(...args),
    DELETE: (...args: unknown[]) => mockDelete(...args),
  },
  unwrap: (call: Promise<unknown>) => call,
}));

const bar: OwnFoodForm = {
  ...EMPTY_FOOD_FORM,
  name: ' Protein bar ',
  basis: 'serving',
  serving: '50',
  kcal: '250',
  protein: '10',
  fat: '9',
  carbs: '30',
};

describe('own foods (algorithms.md 13.4)', () => {
  it('rounds half up on the decimal value', () => {
    expect(roundHalfUp2(0.125)).toBe(0.13);
    expect(roundHalfUp2(1.005)).toBe(1.01);
    expect(roundHalfUp2(2.674999)).toBe(2.67);
    expect(perHundred(10, 30)).toBe(33.33);
    expect(perHundred(20, 30)).toBe(66.67);
  });

  // 13.4 vector: a 50 g bar of 250 kcal, P 10, F 9, C 30 → per 100 g 500 kcal, P 20, F 18, C 60
  it('converts per-serving values to per 100 g', () => {
    expect(checkOwnFood(bar)).toEqual({
      input: {
        name: 'Protein bar',
        cals_per_100g: 500,
        protein_per_100g: 20,
        fat_per_100g: 18,
        carbs_per_100g: 60,
        serving_g: 50,
        is_vegetarian: false,
        is_vegan: false,
        allergen_ids: [],
      },
    });
  });

  it('keeps values per 100 g, with an optional usual portion', () => {
    const form = { ...bar, basis: 'per100' as const, serving: '', allergen_ids: [5, 2] };
    expect(checkOwnFood(form)).toEqual({
      input: expect.objectContaining({
        cals_per_100g: 250,
        protein_per_100g: 10,
        serving_g: null,
        allergen_ids: [2, 5],
      }),
    });
    expect(checkOwnFood({ ...form, serving: '30' })).toEqual({ input: expect.objectContaining({ serving_g: 30 }) });
  });

  it('checks the limits of section 0, after the conversion', () => {
    const errorsOf = (form: OwnFoodForm) => {
      const checked = checkOwnFood(form);
      return 'errors' in checked ? checked.errors : {};
    };
    expect(errorsOf({ ...bar, name: '' })).toEqual({ name: 'Enter a name.' });
    expect(errorsOf({ ...bar, serving: '' })).toEqual({ serving: 'Enter grams, at most 1 decimal.' });
    expect(errorsOf({ ...bar, serving: '2001' })).toEqual({ serving: 'Enter 1 to 2000 g.' });
    // 500 kcal in a 50 g serving is 1000 kcal per 100 g
    expect(errorsOf({ ...bar, kcal: '500' })).toEqual({ kcal: 'That is 1000 kcal per 100 g; at most 900.' });
    expect(errorsOf({ ...bar, protein: '51' })).toEqual({ protein: 'That is 102 g (per 100 g); at most 100 g.' });
    expect(errorsOf({ ...bar, protein: '20', fat: '10', carbs: '21' })).toEqual({
      macros: 'Protein, fat and carbs add up to 102 g per 100 g; 100 g of food holds at most 100 g.',
    });
    expect(errorsOf({ ...bar, basis: 'per100', protein: '40', fat: '30', carbs: '30' })).toEqual({});
    expect(errorsOf({ ...bar, kcal: '1.234' })).toEqual({ kcal: 'Enter a number, at most 2 decimals.' });
    expect(errorsOf({ ...bar, vegan: true })).toEqual({ vegan: 'A vegan food is also vegetarian.' });
  });

  it('shows a stored food per 100 g', () => {
    const food = {
      name: 'Bar',
      cals_per_100g: 500,
      protein_per_100g: 20,
      fat_per_100g: 18,
      carbs_per_100g: 60,
      default_portion_g: 50,
      is_vegetarian: true,
      is_vegan: false,
      allergen_ids: [3],
    } as FoodItem;
    expect(foodToForm(food)).toEqual({
      name: 'Bar',
      basis: 'per100',
      serving: '50',
      kcal: '500',
      protein: '20',
      fat: '18',
      carbs: '60',
      vegetarian: true,
      vegan: false,
      allergen_ids: [3],
    });
    expect(foodToForm({ ...food, default_portion_g: 100 }).serving).toBe('');
  });

  it('explains the answers of POST and PATCH /foods', () => {
    const error = (status: number, code: string) =>
      new ApiError(status, 'x', 'x', [{ field: 'body', code, message: 'x' }]);
    expect(ownFoodSaveError(error(409, 'duplicate'))).toEqual({
      field: 'name',
      message: 'You already have a food with this name.',
    });
    expect(ownFoodSaveError(error(409, 'limit_reached'))?.message).toBe(
      'You have 500 own foods. Delete one to add a new one.',
    );
    expect(ownFoodSaveError(error(422, 'macros_over_100'))?.field).toBe('macros');
    expect(ownFoodSaveError(error(422, 'vegan_not_vegetarian'))?.field).toBe('vegan');
    expect(ownFoodSaveError(error(422, 'not_found'))?.message).toBe(
      'An allergen is no longer available. Choose the allergens again.',
    );
    expect(ownFoodSaveError(error(422, 'invalid_value'))).toBeNull();
  });

  it('calls the B-31 endpoints', async () => {
    mockPost.mockResolvedValue({ id: 9 });
    mockPatch.mockResolvedValue({ id: 9 });
    mockDelete.mockResolvedValue(undefined);
    const input = (checkOwnFood(bar) as { input: never }).input;

    await createOwnFood(input);
    expect(mockPost).toHaveBeenCalledWith('/foods', { body: input });
    await updateOwnFood(9, input);
    expect(mockPatch).toHaveBeenCalledWith('/foods/{food_id}', { params: { path: { food_id: 9 } }, body: input });
    await deleteOwnFood(9);
    expect(mockDelete).toHaveBeenCalledWith('/foods/{food_id}', { params: { path: { food_id: 9 } } });
  });
});

describe('one-off items (algorithms.md 13.5)', () => {
  // 13.5 vector: one-off "Chocolate bar" 244 kcal, P 4.3, F 12.0, C 30.5
  const chocolate = { ...EMPTY_ONE_OFF, name: 'Chocolate bar', kcal: '244', protein: '4.3', fat: '12', carbs: '30.5' };

  it('keeps the values of the eaten amount as entered; grams are optional', () => {
    const checked = checkOneOff(chocolate, false);
    expect('item' in checked && toCustomItemInput(checked.item)).toEqual({
      name: 'Chocolate bar',
      grams: null,
      kcal: 244,
      protein: 4.3,
      fat: 12,
      carbs: 30.5,
    });
    expect('item' in checked && checked.food).toBeNull();
  });

  it('checks the limits of section 0', () => {
    const errorsOf = (form: typeof chocolate, save = false) => {
      const checked = checkOneOff(form, save);
      return 'errors' in checked ? checked.errors : {};
    };
    expect(errorsOf({ ...chocolate, kcal: '5001' })).toEqual({ kcal: 'Enter 0 to 5000.' });
    expect(errorsOf({ ...chocolate, fat: '501' })).toEqual({ fat: 'Enter 0 to 500.' });
    expect(errorsOf({ ...chocolate, grams: '0.05' })).toEqual({ grams: 'Enter grams, at most 1 decimal.' });
    expect(errorsOf({ ...chocolate, grams: '5000.1' })).toEqual({ grams: 'Enter 0.1 to 5000 g.' });
    expect(errorsOf({ ...chocolate, name: ' ' })).toEqual({ name: 'Enter a name.' });
  });

  it('saves it as an own food for later from the grams eaten', () => {
    expect(checkOneOff(chocolate, true)).toEqual({
      errors: { grams: 'Enter the grams you ate, to save it as your food.' },
    });
    expect(checkOneOff({ ...chocolate, grams: '2500' }, true)).toEqual({
      errors: { grams: 'To save it as your food, enter 1 to 2000 g.' },
    });
    const checked = checkOneOff({ ...chocolate, grams: '50' }, true);
    expect('food' in checked && checked.food).toEqual({
      name: 'Chocolate bar',
      cals_per_100g: 488,
      protein_per_100g: 8.6,
      fat_per_100g: 24,
      carbs_per_100g: 61,
      serving_g: 50,
      is_vegetarian: false,
      is_vegan: false,
      allergen_ids: [],
    });
    // 244 kcal in 20 g is 1220 kcal per 100 g: fine to log once, not as a food
    expect(checkOneOff({ ...chocolate, grams: '20' }, true)).toEqual({
      errors: { food: 'It cannot be saved as your food: That is 1220 kcal per 100 g; at most 900.' },
    });
  });
});
