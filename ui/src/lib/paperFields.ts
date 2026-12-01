import type { QualityGrade, QualityKey } from './api-types';

/** The study designs the backend can report, in display order. */
export const DESIGNS = [
  'controlled experiment',
  'observational or field study',
  'survey or questionnaire',
  'case study',
  'qualitative study',
  'system or tool paper',
  'modelling or simulation',
  'review',
  'theory or position paper',
  'other',
] as const;

/** The reporting-completeness items, in column order. */
export const QUALITY_KEYS: readonly QualityKey[] = ['aim', 'method_fit', 'data', 'checked', 'limitations'];

export const QUALITY_LABELS: Record<QualityKey, string> = {
  aim: 'Aim stated',
  method_fit: 'Method fits the aim',
  data: 'Data described',
  checked: 'Results checked',
  limitations: 'Limitations stated',
};

/** Short text for a grade, so the table is readable without colour. */
export const GRADE_TEXT: Record<QualityGrade, string> = { yes: 'Y', partly: 'P', no: 'N', na: 'n.a.' };
export const GRADE_WORDS: Record<QualityGrade, string> = {
  yes: 'yes',
  partly: 'partly',
  no: 'no',
  na: 'not applicable',
};
