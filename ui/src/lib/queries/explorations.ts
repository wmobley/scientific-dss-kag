import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSyncExternalStore } from 'react';

import { api } from '../api';
import type { Exploration, Part, PartInput } from '../api-types';
import { enqueue, inFlightFor, onInFlightChange, track } from '../serial';

import { keys } from './keys';

export function useExplorations(domainId: string, enabled = true) {
  return useQuery({
    queryKey: keys.explorations(domainId),
    queryFn: () => api.explorations(domainId),
    enabled,
    select: (d) => d.explorations,
  });
}

export function useExploration(domainId: string, eid: string | undefined) {
  return useQuery({
    queryKey: keys.exploration(domainId, eid ?? ''),
    queryFn: () => api.exploration(domainId, eid ?? ''),
    enabled: Boolean(eid),
  });
}

/** Which parts of an exploration have a request in flight right now (survives refetches; see lib/serial.ts). */
export function useInFlight(eid: string | undefined): ReadonlySet<string> {
  return useSyncExternalStore(
    onInFlightChange,
    () => inFlightFor(eid ?? ''),
    () => new Set<string>(),
  );
}

/** Every mutation below writes the exploration the service returns straight into the cache, then refreshes the list. */
function useExplorationWriter(domainId: string) {
  const qc = useQueryClient();
  return {
    put: (x: Exploration) => {
      qc.setQueryData(keys.exploration(domainId, x.id), x);
      void qc.invalidateQueries({ queryKey: keys.explorations(domainId) });
    },
    refresh: (eid: string) => qc.invalidateQueries({ queryKey: keys.exploration(domainId, eid) }),
  };
}

export function useStartExploration(domainId: string) {
  const w = useExplorationWriter(domainId);
  return useMutation({
    mutationFn: async (question: string) => {
      const created = await api.createExploration(domainId, question);
      const planned = await api.plan(domainId, created.id);
      w.put(planned);
      return planned;
    },
  });
}

export function useAttachNotes(domainId: string) {
  const w = useExplorationWriter(domainId);
  return useMutation({
    /** One part at a time, in order; stops at the first failure (service.js's behaviour). */
    mutationFn: async (input: { eid: string; parts: Part[]; count: number }) => {
      for (const part of input.parts) {
        let failed: unknown = null;
        await enqueue(input.eid, part.id, async () => {
          try {
            w.put(await api.notes(domainId, input.eid, part.id, input.count));
          } catch (error) {
            failed = error;
          }
        });
        if (failed) throw failed;
      }
    },
  });
}

export function useAnswerParts(domainId: string) {
  const w = useExplorationWriter(domainId);
  return useMutation({
    /** Answers run in parallel (as service.js did); the exploration is re-read once at the end. */
    mutationFn: async (input: { eid: string; partIds: string[] }) => {
      const results = await track(input.eid, input.partIds, () =>
        Promise.allSettled(input.partIds.map((id) => api.answerPart(domainId, input.eid, id))),
      );
      await w.refresh(input.eid);
      const failed = results.find((r): r is PromiseRejectedResult => r.status === 'rejected');
      if (failed) throw failed.reason;
    },
  });
}

export function useExpandPart(domainId: string) {
  const w = useExplorationWriter(domainId);
  const answer = useAnswerParts(domainId);
  return useMutation({
    mutationFn: async (input: { eid: string; partId: string }) => {
      const expanded = await api.expandPart(domainId, input.eid, input.partId);
      w.put(expanded);
      const subparts = expanded.parts.filter(
        (p) => p.parent_id === input.partId && p.kind === 'subpart' && p.status !== 'answered',
      );
      if (subparts.length) await answer.mutateAsync({ eid: input.eid, partIds: subparts.map((p) => p.id) });
    },
  });
}

export function useFollowUp(domainId: string) {
  const w = useExplorationWriter(domainId);
  return useMutation({
    mutationFn: async (input: { eid: string; partId: string; question: string }) =>
      track(input.eid, [input.partId], async () =>
        w.put(await api.followUp(domainId, input.eid, input.partId, input.question)),
      ),
  });
}

export function useRemovePaper(domainId: string) {
  const w = useExplorationWriter(domainId);
  return useMutation({
    mutationFn: async (input: { eid: string; partId: string; sourceId: string }) =>
      w.put(await api.removePaper(domainId, input.eid, input.partId, input.sourceId)),
  });
}

export function useSetParts(domainId: string) {
  const w = useExplorationWriter(domainId);
  return useMutation({
    mutationFn: async (input: { eid: string; parts: PartInput[] }) => {
      const x = await api.setParts(domainId, input.eid, input.parts);
      w.put(x);
      return x;
    },
  });
}

export function useOverview(domainId: string) {
  const w = useExplorationWriter(domainId);
  return useMutation({ mutationFn: async (eid: string) => w.put(await api.overview(domainId, eid)) });
}

export function usePromote(domainId: string) {
  const w = useExplorationWriter(domainId);
  return useMutation({
    mutationFn: async (eid: string) => {
      const out = await api.promote(domainId, eid);
      await w.refresh(eid);
      return out;
    },
  });
}

export function useDeleteExploration(domainId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (eid: string) => api.deleteExploration(domainId, eid),
    onSuccess: (_out, eid) => {
      qc.removeQueries({ queryKey: keys.exploration(domainId, eid) });
      void qc.invalidateQueries({ queryKey: keys.explorations(domainId) });
    },
  });
}
