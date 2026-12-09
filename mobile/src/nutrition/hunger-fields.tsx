import { AppText } from '@/components/app-text';
import { OptionGroup } from '@/components/option-group';

const HUNGER_OPTIONS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((value) => ({ value, label: String(value) }));

export type Hunger = { before: number | null; after: number | null };

type HungerFieldsProps = {
  value: Hunger;
  onChange: (value: Hunger) => void;
};

/** Hunger before and after a meal, 1–10, both optional (FR-A3); a second tap clears a level */
export function HungerFields({ value, onChange }: HungerFieldsProps) {
  return (
    <>
      <AppText variant="caption" color="textMuted">
        1 = not hungry at all, 10 = very hungry.
      </AppText>
      <OptionGroup
        label="Before the meal"
        options={HUNGER_OPTIONS}
        value={value.before}
        onChange={(level) => onChange({ ...value, before: level === value.before ? null : level })}
      />
      <OptionGroup
        label="After the meal"
        options={HUNGER_OPTIONS}
        value={value.after}
        onChange={(level) => onChange({ ...value, after: level === value.after ? null : level })}
      />
    </>
  );
}
