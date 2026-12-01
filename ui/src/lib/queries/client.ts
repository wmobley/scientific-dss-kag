import { QueryClient } from '@tanstack/react-query';

import { ApiError } from '../api';

/**
 * One client for the app. Errors from the service are never retried (a 4xx is an answer, not a hiccup); network errors
 * are retried once. Queries refetch when the window regains focus, so a second reviewer's decisions show up without a
 * reload.
 */
export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: (count, error) => !(error instanceof ApiError) && count < 1,
        refetchOnWindowFocus: true,
        staleTime: 10_000,
      },
      mutations: { retry: false },
    },
  });
}
