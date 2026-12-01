import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api } from '../api';
import type { Decision, QuestionsResponse } from '../api-types';

import { keys } from './keys';

export function useQuestions(domainId: string, enabled = true) {
  return useQuery({ queryKey: keys.questions(domainId), queryFn: () => api.questions(domainId), enabled });
}

export interface ReviewInput {
  questionId: string;
  decision: Decision;
  editedCase?: Record<string, unknown>;
}

/**
 * A decision applies optimistically: the row shows the new decision at once and rolls back if the call fails. The
 * computed status (accepted, pending, disagreement) is the server's business, so only `my_decision` is predicted.
 */
export function useReview(domainId: string) {
  const qc = useQueryClient();
  const key = keys.questions(domainId);
  return useMutation({
    mutationFn: (input: ReviewInput) => api.review(domainId, input.questionId, input.decision, input.editedCase),
    onMutate: async (input) => {
      await qc.cancelQueries({ queryKey: key });
      const previous = qc.getQueryData<QuestionsResponse>(key);
      if (previous) {
        qc.setQueryData<QuestionsResponse>(key, {
          ...previous,
          questions: previous.questions.map((q) =>
            q.id === input.questionId ? { ...q, my_decision: input.decision } : q,
          ),
        });
      }
      return { previous };
    },
    onError: (_error, _input, context) => {
      if (context?.previous) qc.setQueryData(key, context.previous);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: key }),
  });
}

export function useSettle(domainId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { questionId: string; decision: Decision }) =>
      api.settle(domainId, input.questionId, input.decision),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.questions(domainId) }),
  });
}

export function useAddQuestion(domainId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { id: string; query: string; rubric: string; expected_sources: string[] }) =>
      api.addQuestion(domainId, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.questions(domainId) }),
  });
}
