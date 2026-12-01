import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { ApiError, api } from '../api';
import type { Job, JobKind, Reference } from '../api-types';

import { keys } from './keys';

export function useUploads(domainId: string, enabled = true) {
  return useQuery({ queryKey: keys.uploads(domainId), queryFn: () => api.uploads(domainId), enabled });
}

/** Members cannot read jobs (403); the page shows "No jobs yet" for them rather than an error, as service.js did. */
export function useJobs(domainId: string, enabled = true) {
  return useQuery({
    queryKey: keys.jobs(domainId),
    queryFn: async (): Promise<Job[]> => {
      try {
        return (await api.jobs(domainId)).jobs;
      } catch (error) {
        if (error instanceof ApiError && (error.status === 403 || error.status === 404)) return [];
        throw error;
      }
    },
    enabled,
  });
}

export interface UploadOutcome {
  file: File;
  ok: boolean;
  message?: string;
}

/** Uploads run one file at a time (as service.js did); each outcome is reported, the list refreshes at the end. */
export function useUploadFiles(domainId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: { files: File[]; onProgress?: (done: UploadOutcome[]) => void }) => {
      const done: UploadOutcome[] = [];
      for (const file of input.files) {
        try {
          await api.upload(domainId, file);
          done.push({ file, ok: true });
        } catch (error) {
          done.push({ file, ok: false, message: error instanceof Error ? error.message : String(error) });
        }
        input.onProgress?.([...done]);
      }
      return done;
    },
    onSettled: () => qc.invalidateQueries({ queryKey: keys.uploads(domainId) }),
  });
}

export function useStartJob(domainId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (kind: JobKind) => api.startJob(domainId, kind),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.jobs(domainId) }),
  });
}

export function useJobAction(domainId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { jobId: string; action: 'cancel' | 'retry' }) =>
      input.action === 'cancel' ? api.cancelJob(domainId, input.jobId) : api.retryJob(domainId, input.jobId),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.jobs(domainId) }),
  });
}

export function useSetReferences(domainId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { reviewUpload: string | null; references: Reference[] }) =>
      api.setReferences(domainId, input.reviewUpload, input.references),
    onSettled: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: keys.uploads(domainId) }),
        qc.invalidateQueries({ queryKey: keys.domain(domainId) }),
      ]),
  });
}

export function usePublish(domainId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.publish(domainId),
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: keys.domains }),
        qc.invalidateQueries({ queryKey: keys.domain(domainId) }),
      ]),
  });
}
