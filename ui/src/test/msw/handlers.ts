/**
 * Stand-in service for the interface tests. Response shapes follow the Python test fixtures (tests/test_service_api.py,
 * tests/test_explorer.py) and the seeded demo server (scripts/demo_service.py).
 */
import { HttpResponse, http } from 'msw';

import type { AskResponse, DomainSummary, Exploration, Me, QuestionsResponse } from '@/lib/api-types';

export const me: Me = {
  username: 'alice',
  projects: { 'gw-team': 'admin' },
  can_create_projects: true,
  has_access: true,
};

export const domains: DomainSummary[] = [
  {
    id: 'vbd',
    project_id: 'gw-team',
    title: 'Vector-borne disease species distribution modeling',
    status: 'published',
    role: 'admin',
    published_at: '2026-12-01T10:00:00',
    scorecard: {
      run_id: 'run-1',
      corpus_version: 'v1',
      sets: {
        sentences: {
          questions: 1,
          agreement_no_answer_as_zero: 1,
          paper_recall: 1,
          fact_passage_recall: null,
          ceiling: 'drafted from single-paper sentences',
        },
      },
      coverage: { ingested: 9, cited: 12, missing: ['x'] },
    },
  },
  {
    id: 'vbd-draft',
    project_id: 'gw-team',
    title: 'Groundwater subsidence (draft)',
    status: 'draft',
    role: 'admin',
    published_at: null,
    scorecard: null,
  },
];

export const askResponse: AskResponse = {
  mode: 'plain',
  experimental: false,
  answer: {
    status: 'answered',
    text: 'A combined finding [ev-predictors].\n\nA second point the sources agree on [ev-decision, ev-predictors].',
    gaps: ['Nothing on cost [ev-decision]'],
    uncertainties: [],
  },
  citations: [
    { id: 'ev-predictors', source_id: 'src-1', title: 'Environmental predictor readiness', year: 2019 },
    { id: 'ev-decision', source_id: 'src-2', title: 'Decision formulation', year: 2017 },
  ],
  scorecard: domains[0]!.scorecard,
};

export const exploration: Exploration = {
  id: 'x-1',
  question: 'What methods are used to model where mosquitoes occur, and how are they validated?',
  axis: 'kinds of methods',
  status: 'answering',
  overview: null,
  overview_cited: [],
  promoted_question_id: null,
  created_by: 'alice',
  created_at: '2026-12-01T10:00:00',
  can_delete: true,
  citations: {
    'ev-maxent': { id: 'ev-maxent', source_id: 'src-3', title: 'Presence-background habitat modeling', year: 2018 },
    'ev-sampling': {
      id: 'ev-sampling',
      source_id: 'src-4',
      title: 'Spatial validation and biased occurrences',
      year: 2020,
    },
  },
  parts: [
    {
      id: 'p-1',
      parent_id: null,
      kind: 'part',
      position: 0,
      label: 'Habitat models',
      question: 'How do presence-background habitat models estimate where mosquitoes occur?',
      facets: ['What predictors do habitat models need?', 'What are the limits of habitat models?'],
      status: 'answered',
      answer: 'A part finding [ev-maxent]. Another [ev-sampling].',
      cited: ['ev-maxent', 'ev-sampling'],
      failure: null,
      attached: [
        {
          source_id: 'src-3',
          cited: true,
          title: 'Presence-background habitat modeling',
          year: 2018,
          summary: 'Summary of the paper.',
          findings: ['A finding about habitat validation'],
        },
        { source_id: 'src-5', cited: false, title: 'An unrelated paper', year: 2015, summary: null, findings: [] },
      ],
    },
    {
      id: 'p-2',
      parent_id: null,
      kind: 'part',
      position: 1,
      label: 'Validation',
      question: 'How are mosquito occurrence models validated across space?',
      facets: ['What biases affect validation?'],
      status: 'pending',
      answer: null,
      cited: [],
      failure: null,
      attached: [],
    },
    {
      id: 'p-1a',
      parent_id: 'p-1',
      kind: 'subpart',
      position: 0,
      label: 'What predictors',
      question: 'What predictors do habitat models need?',
      facets: [],
      status: 'pending',
      answer: null,
      cited: [],
      failure: null,
      attached: [],
    },
    {
      id: 'f-1',
      parent_id: 'p-1',
      kind: 'followup',
      position: 0,
      label: 'Which predictor',
      question: 'Which predictor matters most?',
      facets: [],
      status: 'answered',
      answer: 'A follow-up finding [ev-maxent].',
      cited: ['ev-maxent'],
      failure: null,
      attached: [],
    },
  ],
};

export const questions: QuestionsResponse = {
  required_reviewers: 2,
  accepted: 1,
  pending: ['q-p-1', 'q-r-1'],
  rejected: ['q-s-2'],
  disagreements: [],
  questions: [
    {
      id: 'q-r-1',
      question_set: 'research',
      origin: 'drafted',
      case: {
        query: 'What methods are used?',
        section: '2',
        expected_sources: ['a', 'b'],
        cited_not_ingested: 2,
        linked_questions: { paragraph: [{ id: 'q-p-1', query: 'How do habitat models use climate data?' }] },
      },
      check: null,
      my_decision: null,
      status: 'pending',
      reviews: 0,
      agreed: null,
    },
    {
      id: 'q-r-1a',
      question_set: 'research',
      origin: 'drafted',
      case: { query: 'What predictors do habitat models need?', parent: 'q-r-1', kind: 'subsection', section: '2.1' },
      check: null,
      my_decision: null,
      status: 'pending',
      reviews: 0,
      agreed: null,
    },
    {
      id: 'q-p-1',
      question_set: 'paragraphs',
      origin: 'drafted',
      case: {
        query: 'How do habitat suitability models use climate data?',
        rubric: 'Temperature and rainfall predictors.',
      },
      check: { supported: true },
      my_decision: null,
      status: 'pending',
      reviews: 0,
      agreed: null,
    },
    {
      id: 'q-s-1',
      question_set: 'sentences',
      origin: 'drafted',
      case: { query: 'Where do Aedes mosquitoes breed in cities?', rubric: 'Standing water in containers.' },
      check: { supported: false },
      my_decision: 'accept',
      status: 'accepted',
      reviews: 2,
      agreed: { query: 'Where do Aedes mosquitoes breed in cities?', rubric: 'Standing water in containers.' },
    },
    {
      id: 'q-s-2',
      question_set: 'sentences',
      origin: 'drafted',
      case: { query: 'Which temperature range limits dengue transmission?', rubric: 'Roughly 18 to 34 degrees C.' },
      check: null,
      my_decision: 'reject',
      status: 'rejected',
      reviews: 1,
      agreed: null,
    },
  ],
};

export const handlers = [
  http.get('/auth-config', () =>
    HttpResponse.json({
      client_id: 'dsskag-dev',
      authorize_url: 'https://portals.tapis.io/v3/oauth2/authorize',
      logout_url: 'https://portals.tapis.io/v3/oauth2/logout',
    }),
  ),
  http.get('/me', ({ request }) => {
    const auth = request.headers.get('authorization') ?? request.headers.get('x-dev-user');
    if (!auth)
      return HttpResponse.json({ detail: { code: 'unauthorized', message: 'sign-in required' } }, { status: 401 });
    if (auth === 'Bearer expired')
      return HttpResponse.json({ detail: { code: 'unauthorized', message: 'expired' } }, { status: 401 });
    if (auth === 'nobody')
      return HttpResponse.json({
        ...me,
        username: 'nobody',
        projects: {},
        can_create_projects: false,
        has_access: false,
      });
    return HttpResponse.json(me);
  }),
  http.get('/domains', () => HttpResponse.json({ domains })),
  http.get('/domains/:id', ({ params }) => {
    const d = domains.find((x) => x.id === params.id);
    return d
      ? HttpResponse.json({ ...d, coverage: d.scorecard?.coverage ?? null })
      : HttpResponse.json({ detail: { code: 'not_found', message: 'Not found.' } }, { status: 404 });
  }),
  http.get('/domains/:id/passages/:eid', ({ params }) =>
    HttpResponse.json({
      id: params.eid,
      source_id: 'src-1',
      title: 'A paper',
      passage: `Passage text for ${String(params.eid)}.`,
    }),
  ),
  http.post('/domains/:id/ask', async ({ request }) => {
    const body = (await request.json()) as { query: string; mode: string };
    if (body.query.includes('limit'))
      return HttpResponse.json(
        { detail: { code: 'daily_limit', message: 'The daily question limit is reached; try again tomorrow.' } },
        { status: 429 },
      );
    return HttpResponse.json({ ...askResponse, mode: body.mode, experimental: body.mode === 'in_depth' });
  }),
  http.get('/domains/:id/explorations', () =>
    HttpResponse.json({
      explorations: [
        {
          id: exploration.id,
          question: exploration.question,
          axis: exploration.axis,
          status: exploration.status,
          created_by: 'alice',
          created_at: exploration.created_at,
          promoted_question_id: null,
        },
      ],
    }),
  ),
  http.get('/domains/:id/explorations/:eid', () => HttpResponse.json(exploration)),
  http.post('/domains/:id/explorations/:eid/parts/:pid/notes', () => HttpResponse.json(exploration)),
  http.post('/domains/:id/explorations/:eid/parts/:pid/answer', () => HttpResponse.json(exploration)),
  http.get('/domains/:id/questions', () => HttpResponse.json(questions)),
  http.post('/domains/:id/questions/:qid/review', async ({ params, request }) => {
    const body = (await request.json()) as { decision: string };
    return HttpResponse.json({ question_id: params.qid, decision: body.decision });
  }),
  http.get('/domains/:id/uploads', () =>
    HttpResponse.json({
      uploads: [{ id: 'up-1', filename: 'walling-2017-review.pdf', bytes: 1234, reference_key: null }],
      coverage: { ingested: 9, cited: 12 },
    }),
  ),
  http.get('/domains/:id/jobs', () =>
    HttpResponse.json({
      jobs: [
        {
          id: 'job-1',
          domain_id: 'vbd',
          kind: 'process',
          state: 'running',
          step: 'extract',
          error: null,
          created_at: '2026-12-01T10:00:00',
        },
      ],
    }),
  ),
  http.get('/projects/:pid/members', () =>
    HttpResponse.json({
      members: [
        { username: 'alice', role: 'admin' },
        { username: 'max', role: 'member' },
      ],
    }),
  ),
];
