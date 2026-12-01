import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HttpResponse, http } from 'msw';
import { describe, expect, it } from 'vitest';

import type { Agreement, LabelCheckView, LabelPaper } from '@/lib/api-types';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/render';

const agreement = (agree: number | null): Agreement => ({
  n: 2,
  agree,
  agree_95: [agree, agree],
  ac1: agree,
  ac1_95: [agree, agree],
});

const blind: LabelPaper = {
  source_id: 's1',
  title: 'Blind paper',
  year: 2020,
  venue: 'Journal A',
  doi: '10.1/blind',
  summary: 'A summary.',
  my_value: null,
  my_note: null,
  reviewed_by_me: false,
  reviews: 1,
  revealed: false,
  can_review: true,
};
const revealed: LabelPaper = {
  ...blind,
  source_id: 's2',
  title: 'Revealed paper',
  doi: null,
  reviews: 2,
  revealed: true,
  can_review: false,
  model: 'cohort',
  review_values: [
    { reviewer: 'bob', value: 'cohort', note: 'clear' },
    { reviewer: 'cara', value: 'rct', note: null },
  ],
  agreed: null,
  settled: null,
  can_settle: true,
  needs_settle: true,
};

const base: LabelCheckView = {
  field: 'design',
  allowed: ['cohort', 'rct'],
  labels: { cohort: 'Cohort study', rct: 'Randomised trial' },
  drafted: 12,
  pass_mark: 0.8,
  sample: null,
  papers: [],
  report: null,
  shown: false,
  stale: false,
  can_show: false,
};
const sampled: LabelCheckView = {
  ...base,
  sample: { size: 2, seed: 1, drawn_by: 'alice', model: null },
  papers: [blind, revealed],
  report: {
    papers: 2,
    reviewed: 1,
    agreed: 0,
    complete: false,
    passed: false,
    pass_mark: 0.8,
    reviewers_required: 2,
    person_vs_person: agreement(0.5),
    model_vs_agreed: agreement(null),
    model_vs_rerun: agreement(0.9),
  },
};

const url = '/domains/:id/labels/design';

describe('Labels to check', () => {
  it('offers to draw a sample when there is none', async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      http.get(url, () => HttpResponse.json(base)),
      http.post(`${url}/sample`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(sampled);
      }),
    );
    renderApp('/domains/vbd/review?section=labels');
    expect(await screen.findByText('12 papers have a drafted label.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Draw a sample' }));
    expect(await screen.findByText('Blind paper')).toBeInTheDocument();
    expect(body).toEqual({ replace: false });
  });

  it('hides the model and other reviewers on a blind row, and shows them once revealed', async () => {
    server.use(http.get(url, () => HttpResponse.json(sampled)));
    renderApp('/domains/vbd/review?section=labels');
    const blindRow = await screen.findByRole('article', { name: 'Blind paper' });
    expect(within(blindRow).queryByText(/Model:/)).not.toBeInTheDocument();
    expect(within(blindRow).getByRole('link', { name: 'DOI' })).toHaveAttribute('href', 'https://doi.org/10.1/blind');
    expect(within(blindRow).getByRole('button', { name: 'Save' })).toBeDisabled();
    const row = screen.getByRole('article', { name: 'Revealed paper' });
    expect(within(row).getByText(/bob: Cohort study/)).toBeInTheDocument();
    expect(within(row).getByText(/cara: Randomised trial/)).toBeInTheDocument();
    expect(within(row).getByText('Model: Cohort study')).toBeInTheDocument();
    expect(within(row).getByRole('button', { name: 'Settle' })).toBeInTheDocument();
    expect(screen.getByText(/0 of 2 papers agreed · 1 reviewed by two people/)).toBeInTheDocument();
  });

  it('enables the show button only when the service says it can be shown', async () => {
    const user = userEvent.setup();
    let shown: unknown = null;
    server.use(
      http.get(url, () => HttpResponse.json(sampled)),
      http.post(`${url}/show`, async ({ request }) => {
        shown = await request.json();
        return HttpResponse.json({ ...sampled, shown: true, can_show: true });
      }),
    );
    const { unmount } = renderApp('/domains/vbd/review?section=labels');
    expect(await screen.findByRole('button', { name: 'Show study design in Explore' })).toBeDisabled();
    unmount();

    server.use(http.get(url, () => HttpResponse.json({ ...sampled, can_show: true })));
    renderApp('/domains/vbd/review?section=labels');
    const button = await screen.findByRole('button', { name: 'Show study design in Explore' });
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    expect(await screen.findByText('Shown in Explore')).toBeInTheDocument();
    expect(shown).toEqual({ show: true });
    expect(screen.getByRole('button', { name: 'Hide' })).toBeInTheDocument();
  });

  it('explains an already_reviewed refusal', async () => {
    const user = userEvent.setup();
    server.use(
      http.get(url, () => HttpResponse.json(sampled)),
      http.put(`${url}/papers/:sid`, () =>
        HttpResponse.json({ detail: { code: 'already_reviewed', message: 'raw' } }, { status: 409 }),
      ),
    );
    renderApp('/domains/vbd/review?section=labels');
    const row = await screen.findByRole('article', { name: 'Blind paper' });
    await user.selectOptions(within(row).getByLabelText('Study design'), 'rct');
    await user.click(within(row).getByRole('button', { name: 'Save' }));
    expect(await within(row).findByText(/Both reviewers have already labelled this paper/)).toBeInTheDocument();
  });
});
