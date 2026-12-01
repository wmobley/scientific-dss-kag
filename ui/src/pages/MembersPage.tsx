import { useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';

import { ConfirmButton } from '@/components/common/ConfirmButton';
import { PageTitle } from '@/components/common/PageTitle';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { SelectField, TextField } from '@/components/ui/Field';
import { ErrorMessage, Message } from '@/components/ui/Message';
import { Pill, Tag } from '@/components/ui/Pill';
import { Skeleton } from '@/components/ui/Skeleton';
import { Table } from '@/components/ui/Table';
import { useToast } from '@/components/ui/Toast';
import type { Role } from '@/lib/api-types';
import { useAuth } from '@/lib/auth/useAuth';
import { useDomainList } from '@/lib/domains-context';
import { useMembers, useRemoveMember, useSetMember } from '@/lib/queries/domains';

const ROLE_LEGEND: Record<Role, string> = {
  member: 'asks questions of published domains and uploads papers',
  reviewer: 'also reviews questions and sees domains being built',
  admin: 'also manages members, builds domains and publishes',
};

export default function MembersPage() {
  const { pid } = useParams();
  const { me, isAdminOf } = useAuth();
  const domains = useDomainList();
  const admin = pid ? isAdminOf(pid) : false;
  const members = useMembers(pid, admin);
  const set = useSetMember(pid ?? '');
  const remove = useRemoveMember(pid ?? '');
  const toast = useToast();
  const [username, setUsername] = useState('');
  const [role, setRole] = useState<Role>('member');
  const firstDomain = domains.find((d) => d.project_id === pid);

  if (!pid || !admin) {
    return (
      <>
        <PageTitle text="Members" />
        <Message type="info">Only this project's admins manage its members.</Message>
      </>
    );
  }

  const submit = (ev: FormEvent) => {
    ev.preventDefault();
    const name = username.trim();
    if (!name) return;
    const existing = members.data?.find((m) => m.username === name);
    if (existing && existing.role !== role && !window.confirm(`Change ${name} from ${existing.role} to ${role}?`))
      return;
    set.mutate(
      { username: name, role },
      {
        onSuccess: () => {
          toast({ type: 'success', title: existing ? `${name} is now ${role}` : `${name} added as ${role}` });
          setUsername('');
        },
      },
    );
  };

  return (
    <>
      <nav className="dss-breadcrumb" aria-label="Project">
        <Link to="/">Domains</Link>
        <span aria-hidden="true">/</span>
        {firstDomain ? (
          <Link to={`/domains/${encodeURIComponent(firstDomain.id)}/ask`}>{firstDomain.title}</Link>
        ) : null}
        <span className="dss-small">project {pid}</span>
      </nav>
      <PageTitle
        text="Members"
        lede="Add people by their TACC username. Anyone with a TACC account can sign in; access comes from membership."
      />
      <Card title="Add or change a member">
        <form onSubmit={submit} className="dss-form-row">
          <TextField
            label="TACC username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="off"
            required
          />
          <SelectField
            label="Role"
            value={role}
            onChange={(e) => setRole(e.target.value as Role)}
            className="max-w-[180px]"
          >
            <option value="member">member</option>
            <option value="reviewer">reviewer</option>
            <option value="admin">admin</option>
          </SelectField>
          <Button type="submit" variant="primary" busy={set.isPending}>
            Add or change
          </Button>
        </form>
        {set.isError ? <ErrorMessage error={set.error} scope="inline" /> : null}
        <dl className="dss-small dss-muted m-0 grid grid-cols-[auto_1fr] gap-x-md gap-y-xs">
          {(Object.keys(ROLE_LEGEND) as Role[]).map((r) => (
            <div key={r} className="contents">
              <dt>
                <Tag>{r}</Tag>
              </dt>
              <dd className="m-0">{ROLE_LEGEND[r]}</dd>
            </div>
          ))}
        </dl>
      </Card>
      {members.isPending ? <Skeleton lines={3} /> : null}
      {members.isError ? <ErrorMessage error={members.error} /> : null}
      {members.data ? (
        <Table caption="Project members">
          <thead>
            <tr>
              <th>TACC username</th>
              <th>Role</th>
              <th>
                <span className="dss-visually-hidden">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {members.data.map((m) => (
              <tr key={m.username}>
                <td>{m.username}</td>
                <td>
                  <Pill tone={m.role === 'admin' ? 'running' : 'neutral'}>{m.role}</Pill>
                </td>
                <td>
                  {m.username === me?.username ? (
                    <span className="dss-muted dss-small">you</span>
                  ) : (
                    <ConfirmButton
                      size="small"
                      message={`Remove ${m.username} from project ${pid}?`}
                      onConfirm={() =>
                        remove.mutate(m.username, {
                          onSuccess: () => toast({ type: 'success', title: `${m.username} removed` }),
                        })
                      }
                      busy={remove.isPending}
                    >
                      Remove
                    </ConfirmButton>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
      {remove.isError ? <ErrorMessage error={remove.error} /> : null}
    </>
  );
}
