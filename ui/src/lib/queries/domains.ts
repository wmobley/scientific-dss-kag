import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api } from '../api';
import type { DomainSummary, Role } from '../api-types';

import { keys } from './keys';

export function useDomains(enabled = true) {
  return useQuery({ queryKey: keys.domains, queryFn: api.domains, enabled, select: (d) => d.domains });
}

export function useDomain(id: string | undefined) {
  return useQuery({ queryKey: keys.domain(id ?? ''), queryFn: () => api.domain(id ?? ''), enabled: Boolean(id) });
}

export function usePassage(domainId: string, evidenceId: string | null) {
  return useQuery({
    queryKey: keys.passage(domainId, evidenceId ?? ''),
    queryFn: () => api.passage(domainId, evidenceId ?? ''),
    enabled: Boolean(evidenceId),
    staleTime: Infinity,
  });
}

export function useCreateDomain() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { projectId: string; id: string; title: string; layers: string[] }) =>
      api.createDomain(body.projectId, body.id, body.title, body.layers),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.domains }),
  });
}

export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { id: string; title: string }) => api.createProject(body.id, body.title),
    onSuccess: () =>
      Promise.all([qc.invalidateQueries({ queryKey: keys.me }), qc.invalidateQueries({ queryKey: keys.domains })]),
  });
}

export function useMembers(projectId: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: keys.members(projectId ?? ''),
    queryFn: () => api.members(projectId ?? ''),
    enabled: Boolean(projectId) && enabled,
    select: (d) => d.members,
  });
}

export function useSetMember(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { username: string; role: Role }) => api.setMember(projectId, body.username, body.role),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.members(projectId) }),
  });
}

export function useRemoveMember(projectId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (username: string) => api.removeMember(projectId, username),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.members(projectId) }),
  });
}

/** The role the signed-in person has in a domain's project. */
export function roleOf(domain: DomainSummary | undefined): Role | null {
  return domain?.role ?? null;
}
