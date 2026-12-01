import { useMutation } from '@tanstack/react-query';

import { api } from '../api';
import type { AskMode, AskResponse } from '../api-types';

export interface AskedQuestion {
  id: string;
  query: string;
  mode: AskMode;
  askedAt: number;
  response: AskResponse;
}

export function useAsk(domainId: string) {
  return useMutation({
    mutationFn: (body: { query: string; mode: AskMode }) => api.ask(domainId, body.query, body.mode),
  });
}
