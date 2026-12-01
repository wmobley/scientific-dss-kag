import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api } from '../api';
import type { LabelCheckView } from '../api-types';

import { keys } from './keys';

export function useLabelCheck(domainId: string) {
  return useQuery({ queryKey: keys.labelCheck(domainId), queryFn: () => api.labelCheck(domainId) });
}

/** Every write answers with the whole check, so the cache is replaced with it rather than refetched. */
function useLabelWrite<I>(domainId: string, call: (input: I) => Promise<LabelCheckView>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: call,
    onSuccess: (view) => qc.setQueryData(keys.labelCheck(domainId), view),
  });
}

export interface LabelInput {
  sourceId: string;
  value: string | null;
  note: string | null;
}

export const useDrawLabelSample = (domainId: string) =>
  useLabelWrite(domainId, (replace: boolean) => api.drawLabelSample(domainId, replace));

export const useReviewLabel = (domainId: string) =>
  useLabelWrite(domainId, (i: LabelInput) => api.reviewLabel(domainId, i.sourceId, i.value, i.note));

export const useSettleLabel = (domainId: string) =>
  useLabelWrite(domainId, (i: LabelInput) => api.settleLabel(domainId, i.sourceId, i.value, i.note));

export const useShowLabels = (domainId: string) =>
  useLabelWrite(domainId, (show: boolean) => api.showLabels(domainId, show));
