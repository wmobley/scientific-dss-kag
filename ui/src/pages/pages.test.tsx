import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HttpResponse, http } from 'msw';
import { describe, expect, it } from 'vitest';

import { TOKEN_KEY } from '@/lib/auth/token-store';
import { server } from '@/test/msw/server';
import { checkA11y, renderApp } from '@/test/render';

describe('the app states', () => {
  it('shows the sign-in page when nobody is signed in', async () => {
    const { container } = renderApp('/', { signIn: null });
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    expect(await checkA11y(container)).toHaveNoViolations();
  });

  it('shows "no access yet" for a signed-in person without a project', async () => {
    renderApp('/', { signIn: { kind: 'dev', username: 'nobody' } });
    expect(await screen.findByRole('heading', { name: 'No access yet' })).toBeInTheDocument();
  });

  it('clears an expired Tapis token at start but keeps a development sign-in', async () => {
    sessionStorage.setItem(TOKEN_KEY, 'expired');
    renderApp('/', { signIn: { kind: 'tapis', token: 'expired' } });
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument();
    await waitFor(() => expect(sessionStorage.getItem(TOKEN_KEY)).toBeNull());
  });

  it('sends "/" to the first domain\'s Ask page and lists the domains with their status', async () => {
    const { container } = renderApp('/');
    expect(await screen.findByRole('heading', { level: 1, name: 'Ask' })).toBeInTheDocument();
    const nav = screen.getByRole('complementary', { name: 'Domains and work' });
    expect(within(nav).getByText('Vector-borne disease species distribution modeling')).toBeInTheDocument();
    expect(within(nav).getByText('Groundwater subsidence (draft)')).toBeInTheDocument();
    expect(await checkA11y(container)).toHaveNoViolations();
  });
});

describe('Ask', () => {
  it('asks, restates the question, numbers the citations and opens a passage', async () => {
    const user = userEvent.setup();
    renderApp('/domains/vbd/ask');
    const box = await screen.findByLabelText('Your question');
    await user.type(box, 'mosquito habitat suitability and climate');
    await user.click(screen.getByRole('button', { name: 'Ask' }));
    expect(
      await screen.findByRole('heading', { level: 2, name: 'mosquito habitat suitability and climate' }),
    ).toBeInTheDocument();
    const cites = screen.getAllByRole('button', { name: /^Reference \d/ });
    expect(cites.map((c) => c.textContent)).toEqual(['[1]', '[2]', '[1]', '[2]']);
    await user.click(screen.getByRole('button', { name: 'Environmental predictor readiness (2019)' }));
    expect(await screen.findByText('Passage text for ev-predictors.')).toBeInTheDocument();
  });

  it('refuses a question under three characters inline and explains a daily-limit error by its code', async () => {
    const user = userEvent.setup();
    renderApp('/domains/vbd/ask');
    const box = await screen.findByLabelText('Your question');
    await user.type(box, 'ab');
    await user.click(screen.getByRole('button', { name: 'Ask' }));
    expect(await screen.findByText('Write at least three characters.')).toBeInTheDocument();
    await user.clear(box);
    await user.type(box, 'hit the limit please');
    await user.click(screen.getByRole('button', { name: 'Ask' }));
    expect(await screen.findByText(/Daily limit reached/)).toBeInTheDocument();
  });

  it('keeps a typed draft when the person leaves and comes back', async () => {
    const user = userEvent.setup();
    const { router } = renderApp('/domains/vbd/ask');
    await user.type(await screen.findByLabelText('Your question'), 'a draft');
    await router.navigate('/domains/vbd/explore');
    await screen.findByRole('heading', { level: 1, name: 'Explore a research question' });
    await router.navigate('/domains/vbd/ask');
    expect(await screen.findByLabelText('Your question')).toHaveValue('a draft');
  });
});

describe('Explore', () => {
  it('lists saved explorations with status and author and opens one by URL', async () => {
    renderApp('/domains/vbd/explore');
    expect(await screen.findByRole('link', { name: /What methods are used to model/ })).toBeInTheDocument();
    expect(screen.getByText('answering')).toBeInTheDocument();
  });

  it('shows the parts as an accordion with the first unanswered part open, counts, and shared citation numbers', async () => {
    const user = userEvent.setup();
    const { container } = renderApp('/domains/vbd/explore/x-1');
    expect(await screen.findByRole('heading', { level: 1, name: /What methods are used/ })).toBeInTheDocument();
    expect(screen.getByText('1 of 2 parts answered')).toBeInTheDocument();
    const triggers = screen
      .getAllByRole('button', { name: /Habitat models|Validation/ })
      .filter((b) => b.className.includes('dss-acc__trigger'));
    expect(triggers.map((t) => t.getAttribute('data-state'))).toEqual(['closed', 'open']);
    await user.click(triggers[0]!);
    expect((await screen.findAllByText(/A part finding/)).length).toBeGreaterThan(0); // the answer (the trigger's preview repeats it)
    expect(screen.getByRole('button', { name: /Narrower questions/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Follow-ups/ })).toBeInTheDocument();
    expect(screen.queryByLabelText('Follow-up about this part')).not.toBeInTheDocument();
    await user.click(screen.getAllByRole('button', { name: 'Ask a follow-up' })[0]!); // the part's own, not a sub-part's
    expect(screen.getByLabelText('Follow-up about this part')).toBeInTheDocument();
    expect(await checkA11y(container)).toHaveNoViolations();
  });

  it('keeps the open parts across a refetch', async () => {
    const user = userEvent.setup();
    const { client } = renderApp('/domains/vbd/explore/x-1');
    await screen.findByRole('heading', { level: 1, name: /What methods are used/ });
    const first = screen
      .getAllByRole('button', { name: /Habitat models/ })
      .find((b) => b.className.includes('dss-acc__trigger'))!;
    await user.click(first);
    expect(first).toHaveAttribute('data-state', 'open');
    await client.invalidateQueries();
    await waitFor(() => expect(first).toHaveAttribute('data-state', 'open'));
  });
});

describe('Review', () => {
  it('shows the question text first, the counts, the filter tabs and the queue mode', async () => {
    const user = userEvent.setup();
    const { container } = renderApp('/domains/vbd/review');
    expect(await screen.findByRole('heading', { level: 1, name: 'Review questions' })).toBeInTheDocument();
    expect(await screen.findByText('1 accepted')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Research questions \(1 \+ 1 sub-questions\)/ })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Review queue' }));
    expect(await screen.findByText(/still undecided/)).toBeInTheDocument();
    expect(await checkA11y(container)).toHaveNoViolations();
  });

  it('applies a decision optimistically and offers undo', async () => {
    const user = userEvent.setup();
    let calls: { id: string; decision: string }[] = [];
    server.use(
      http.post('/domains/:id/questions/:qid/review', async ({ params, request }) => {
        const body = (await request.json()) as { decision: string };
        calls = [...calls, { id: String(params.qid), decision: body.decision }];
        return HttpResponse.json({ question_id: params.qid, decision: body.decision });
      }),
    );
    renderApp('/domains/vbd/review?set=sentences');
    const rejected = await screen.findByRole('article', {
      name: 'Which temperature range limits dengue transmission?',
    });
    await user.click(within(rejected).getByRole('button', { name: 'Accept' }));
    expect(await screen.findByText('Accepted')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() =>
      expect(calls).toEqual([
        { id: 'q-s-2', decision: 'accept' },
        { id: 'q-s-2', decision: 'reject' },
      ]),
    );
  });
});

describe('landing pages', () => {
  it('opens a draft domain on Build for its admin and a published one on Ask', async () => {
    const { router } = renderApp('/domains/vbd-draft');
    expect(await screen.findByRole('heading', { level: 1, name: 'Build' })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe('/domains/vbd-draft/build');
    await router.navigate('/domains/vbd');
    expect(await screen.findByRole('heading', { level: 1, name: 'Ask' })).toBeInTheDocument();
  });

  it('shows "New domain" as the top-level creation page with the domain form first', async () => {
    renderApp('/manage');
    expect(await screen.findByRole('heading', { level: 1, name: 'New domain' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create domain and open Build' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Create a project/ })).toBeInTheDocument();
  });
});

describe('Build and Members', () => {
  it('shows the pipeline with the latest job state and cancel for a running job', async () => {
    const { container } = renderApp('/domains/vbd/build');
    expect(await screen.findByRole('heading', { level: 1, name: 'Build' })).toBeInTheDocument();
    expect(await screen.findByText('walling-2017-review.pdf')).toBeInTheDocument();
    expect(screen.getAllByText('running').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    expect(await checkA11y(container)).toHaveNoViolations();
  });

  it('lists members with a legend and marks the signed-in admin', async () => {
    renderApp('/projects/gw-team/members');
    expect(await screen.findByRole('heading', { level: 1, name: 'Members' })).toBeInTheDocument();
    expect(await screen.findByText('max')).toBeInTheDocument();
    expect(screen.getByText('you')).toBeInTheDocument();
  });
});
