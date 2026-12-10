/**
 * Shapes of the service's JSON, written from the return statements in service_api.py and explorer.py (the API declares
 * request models but no response models, so these cannot be generated). tests/test_service_api.py checks that every
 * route of the app appears in lib/api.ts, so a new route fails the suite until the client follows.
 */

export type Role = 'member' | 'reviewer' | 'admin';
export type DomainStatus = 'draft' | 'published' | string;

export interface Me {
  username: string;
  projects: Record<string, Role>;
  can_create_projects: boolean;
  has_access: boolean;
}

export interface AuthConfig {
  client_id: string;
  authorize_url: string;
  logout_url: string;
}

export interface Coverage {
  ingested: number;
  cited: number;
  missing?: string[];
}

export interface ScorecardSet {
  questions: number;
  agreement_no_answer_as_zero: number | null;
  paper_recall: number | null;
  fact_passage_recall: number | null;
  ceiling: string | null;
}

export interface Scorecard {
  run_id: string | null;
  corpus_version: string | null;
  sets: Record<string, ScorecardSet>;
  coverage: Coverage | null;
}

export interface DomainSummary {
  id: string;
  project_id: string;
  title: string;
  status: DomainStatus;
  role: Role;
  published_at: string | null;
  scorecard: Scorecard | null;
}

export interface DomainDetail extends DomainSummary {
  coverage: Coverage | null;
  created_by?: string;
  created_at?: string;
}

export interface Citation {
  id: string;
  source_id: string | null;
  title: string | null;
  year: number | null;
  layer?: string;
  score?: number;
}

export interface Passage {
  id: string;
  source_id: string;
  title: string | null;
  passage: string;
}

export interface Claim {
  text: string;
  evidence_ids: string[];
}

export interface Answer {
  status: 'answered' | 'abstained' | 'failed' | string;
  text?: string | null;
  claims?: Claim[];
  gaps?: string[];
  uncertainties?: string[];
  failure?: { code?: string; message?: string } | null;
}

export type AskMode = 'plain' | 'in_depth';

export interface SearchResult {
  passage_id: string;
  source_id: string;
  title: string | null;
  year: number | null;
  doi: string | null;
  score: number | null;
  layer: string | null;
  support: 'full_text' | 'abstract';
}

export interface SearchResponse {
  corpus_version: string;
  mode: string;
  results: SearchResult[];
}

export interface AskResponse {
  mode: AskMode;
  experimental: boolean;
  answer: Answer;
  citations: Citation[];
  scorecard: Scorecard | null;
}

// ---- review ----

export type QuestionSet = 'research' | 'paragraphs' | 'sentences' | 'human' | string;
export type QuestionStatus = 'accepted' | 'pending' | 'rejected' | 'disagreement';
export type Decision = 'accept' | 'edit' | 'reject';

export interface LinkedQuestion {
  id: string;
  query: string;
}

export interface QuestionCase {
  query?: string;
  rubric?: string;
  section?: string;
  parent?: string;
  kind?: string;
  expected_sources?: string[];
  cited_not_ingested?: number;
  linked_questions?: { paragraph?: LinkedQuestion[]; sentence?: LinkedQuestion[] };
  [key: string]: unknown;
}

export interface Question {
  id: string;
  question_set: QuestionSet;
  origin: string;
  case: QuestionCase;
  check: { supported?: boolean } | null;
  my_decision: Decision | null;
  status: QuestionStatus;
  reviews: number;
  agreed: { query?: string; rubric?: string } | null;
}

export interface QuestionsResponse {
  questions: Question[];
  required_reviewers: number;
  accepted: number;
  pending: string[];
  rejected: string[];
  disagreements: { id: string }[];
}

// ---- build ----

export interface Upload {
  id: string;
  filename: string;
  bytes: number;
  sha256?: string;
  reference_key: string | null;
  uploaded_by?: string;
  pages?: number | null;
  match?: { key?: string } | null;
  extraction?: { ok?: boolean } | null;
}

export interface UploadsResponse {
  uploads: Upload[];
  coverage: Coverage | null;
}

export type JobKind = 'process' | 'check' | 'benchmark';
export type JobState = 'queued' | 'running' | 'waiting' | 'done' | 'failed' | 'cancelled' | string;

export interface Job {
  id: string;
  domain_id: string;
  kind: JobKind | string;
  state: JobState;
  step: string | null;
  error: string | null;
  requested_by?: string;
  created_at?: string;
  updated_at?: string;
}

export interface Member {
  username: string;
  role: Role;
}

export interface Reference {
  key: string;
  title?: string | null;
  doi?: string | null;
  year?: number | null;
}

// ---- explore ----

export type PartKind = 'part' | 'subpart' | 'followup';
export type PartStatus = 'pending' | 'running' | 'answered' | 'failed' | 'stale';

export interface AttachedPaper {
  source_id: string;
  cited: boolean | null;
  title: string | null;
  year: number | null;
  summary: string | null;
  findings: string[];
  // Added for the "About these papers" panel; every one is absent on older responses.
  venue?: string | null;
  countries?: string[];
  first_author_country?: string | null;
  /** Present only when the design field passed its spot-check. */
  design?: string;
  /** Present only when the quality checklist was drafted and checked. */
  quality?: PaperQuality;
}

export type QualityGrade = 'yes' | 'partly' | 'no' | 'na';
export interface QualityItem {
  grade: QualityGrade;
  /** Evidence ids of the passages the grade rests on. */
  passages: string[];
}
export type PaperQuality = Partial<Record<QualityKey, QualityItem>>;
export type QualityKey = 'aim' | 'method_fit' | 'data' | 'checked' | 'limitations';

export interface Part {
  id: string;
  parent_id: string | null;
  kind: PartKind;
  position: number;
  label: string;
  question: string;
  facets: string[];
  status: PartStatus;
  answer: string | null;
  cited: string[];
  failure: string | null;
  attached: AttachedPaper[];
}

export interface ExplorationSummary {
  id: string;
  question: string;
  axis: string | null;
  status: string;
  created_by: string;
  created_at: string;
  promoted_question_id: string | null;
}

export interface Exploration extends ExplorationSummary {
  overview: string | null;
  overview_cited: string[] | null;
  can_delete: boolean;
  parts: Part[];
  citations: Record<string, Citation>;
}

export interface PartInput {
  id?: string;
  label: string;
  question: string;
  facets: string[];
}

export interface Agreement {
  n: number;
  agree: number | null;
  agree_95: [number | null, number | null];
  ac1: number | null;
  ac1_95: [number | null, number | null];
}

export interface LabelReviewValue {
  reviewer: string;
  value: string | null;
  note: string | null;
}

export interface LabelPaper {
  source_id: string;
  title: string | null;
  year: string | number | null;
  venue: string | null;
  doi: string | null;
  summary: string | null;
  my_value: string | null;
  my_note: string | null;
  reviewed_by_me: boolean;
  reviews: number;
  revealed: boolean;
  can_review: boolean;
  /** Only present once both reviewers have submitted. */
  model?: string | null;
  review_values?: LabelReviewValue[];
  agreed?: string | null;
  settled?: string | null;
  /** The reason given with a settled or revised label. */
  settle_note?: string | null;
  /** One reviewer: the label was changed after the model's was revealed (the blind label stays in review_values). */
  revised?: boolean;
  /** The model's label equals the final label. */
  model_matches?: boolean;
  can_settle?: boolean;
  needs_settle?: boolean;
}

export interface LabelReport {
  papers: number;
  reviewed: number;
  agreed: number;
  complete: boolean;
  passed: boolean;
  pass_mark: number;
  /** How many reviewers each paper needs (design 1, quality 2). */
  reviewers_required?: number;
  /** Null when one reviewer is required. */
  person_vs_person: Agreement | null;
  /** One reviewer: the model against each paper's first, blind label (null with two reviewers). */
  model_vs_blind?: Agreement | null;
  /** Papers whose label was changed after the model's was revealed. */
  revised?: number;
  model_vs_agreed: Agreement;
  model_vs_rerun: Agreement;
}

export interface LabelCheckView {
  field: string;
  allowed: string[];
  labels: Record<string, string>;
  drafted: number;
  pass_mark: number;
  reviewers_required?: number;
  sample_size?: number;
  /** What each design means, as given to the model. */
  definitions?: Record<string, string>;
  sample: null | { size: number; seed: number; drawn_by: string; model: string | null };
  papers: LabelPaper[];
  report: LabelReport | null;
  shown: boolean;
  stale: boolean;
  can_show: boolean;
}

export interface ApiErrorDetail {
  code?: string;
  message?: string;
  reasons?: string[];
}
