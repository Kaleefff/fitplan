import { bodyToForm, checkBodyForm, emptyBodyForm, measurementsText, type BodyMetrics } from '@/body/body-api';

const TODAY = '2026-11-18';

const entry: BodyMetrics = {
  id: 3,
  client_uuid: '1b4e28ba-2fa1-11d2-883f-0016d3cca427',
  measured_on: '2026-11-17',
  weight: 80.4,
  waist: 82,
  hip: null,
  chest: null,
  bicep: 35.5,
  thigh: null,
  calf: null,
  fat_percentage: 18,
  recorded_at: '2026-11-17T07:00:00Z',
};

describe('body metrics form (M-17)', () => {
  it('builds the request with empty optional values as null', () => {
    expect(checkBodyForm({ ...emptyBodyForm(TODAY), weight: '80,5', waist: '82' }, TODAY)).toEqual({
      input: {
        measured_on: TODAY,
        weight: 80.5,
        waist: 82,
        hip: null,
        chest: null,
        bicep: null,
        thigh: null,
        calf: null,
        fat_percentage: null,
      },
    });
  });

  it('checks the ranges of BodyMetricsInput', () => {
    const result = checkBodyForm(
      { ...emptyBodyForm('2026-11-19'), weight: '29.9', waist: '0', fat_percentage: '101', calf: 'abc' },
      TODAY,
    );
    expect(result).toEqual({
      errors: {
        measured_on: 'The date cannot be in the future.',
        weight: 'Enter from 30 to 300 kg.',
        waist: 'Enter more than 0, at most 999.99.',
        calf: 'Enter a number, for example 80.5.',
        fat_percentage: 'Enter from 0 to 100.',
      },
    });
    expect(checkBodyForm({ ...emptyBodyForm('18.11.2026'), weight: '' }, TODAY)).toEqual({
      errors: { measured_on: 'Enter the date as YYYY-MM-DD.', weight: 'Enter your weight.' },
    });
    expect(checkBodyForm({ ...emptyBodyForm(TODAY), weight: '300', fat_percentage: '0' }, TODAY)).toHaveProperty(
      'input',
    );
  });

  it('turns a saved measurement into form text and a short line', () => {
    expect(bodyToForm(entry)).toMatchObject({
      weight: '80.4',
      waist: '82',
      bicep: '35.5',
      hip: '',
      fat_percentage: '18',
    });
    expect(measurementsText(entry)).toBe('Waist 82 cm · Biceps 35.5 cm · Fat 18 %');
    expect(measurementsText({ ...entry, waist: null, bicep: null, fat_percentage: null })).toBeNull();
  });
});
