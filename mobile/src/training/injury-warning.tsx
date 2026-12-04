import { WarningNote } from '@/components/warning-note';

/** `injury_warning` of a planned exercise (algorithms.md 4.3, 13.1): it may strain an active injury */
export function InjuryWarning() {
  return <WarningNote text="May strain one of your injuries. Swap it if it hurts." />;
}
