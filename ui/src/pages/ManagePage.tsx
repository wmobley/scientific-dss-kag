import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';

import { PageTitle } from '@/components/common/PageTitle';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Disclosure } from '@/components/ui/Disclosure';
import { SelectField, TextField } from '@/components/ui/Field';
import { ErrorMessage, Message } from '@/components/ui/Message';
import { useToast } from '@/components/ui/Toast';
import { useAuth } from '@/lib/auth/useAuth';
import { useCreateDomain, useCreateProject } from '@/lib/queries/domains';

const ID_HINT = 'lowercase letters, digits and hyphens, up to 60 characters';

/**
 * Creating a domain is the top-level step; building it (papers, pipeline, publish) happens on the domain's own Build
 * page, where this form lands. Project creation sits below for the few people allowed to do it.
 */
export default function ManagePage() {
  const { me } = useAuth();
  const adminProjects = Object.entries(me?.projects ?? {})
    .filter(([, role]) => role === 'admin')
    .map(([id]) => id);
  return (
    <>
      <PageTitle
        text="New domain"
        lede="A domain is one review paper and the papers it cites. It starts as a draft that only reviewers and admins see; you build it on its Build page, then publish it to members."
      />
      {adminProjects.length ? (
        <CreateDomain projects={adminProjects} />
      ) : (
        <Message type="info">You are not an admin of any project, so you cannot create domains.</Message>
      )}
      {me?.can_create_projects ? (
        <Disclosure summary="Create a project" size="small">
          <p className="dss-small dss-muted mb-sm">
            A project groups people; its admins create domains and manage members.
          </p>
          <CreateProject />
        </Disclosure>
      ) : null}
    </>
  );
}

function CreateDomain({ projects }: { projects: string[] }) {
  const create = useCreateDomain();
  const toast = useToast();
  const navigate = useNavigate();
  const [project, setProject] = useState(projects[0] ?? '');
  const [id, setId] = useState('');
  const [title, setTitle] = useState('');
  const [layers, setLayers] = useState('');
  const submit = (ev: FormEvent) => {
    ev.preventDefault();
    const domainId = id.trim();
    create.mutate(
      {
        projectId: project,
        id: domainId,
        title: title.trim(),
        layers: layers
          .split(/[,\s]+/)
          .map((l) => l.trim())
          .filter(Boolean),
      },
      {
        onSuccess: () => {
          toast({ type: 'success', title: `Domain ${title.trim()} created`, description: 'Upload its papers next.' });
          navigate(`/domains/${encodeURIComponent(domainId)}/build`);
        },
      },
    );
  };
  return (
    <Card title="Create a domain">
      <form onSubmit={submit} className="flex flex-col gap-md">
        <div className="dss-form-grid">
          {projects.length > 1 ? (
            <SelectField label="Project" value={project} onChange={(e) => setProject(e.target.value)}>
              {projects.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </SelectField>
          ) : (
            <TextField label="Project" value={project} readOnly />
          )}
          <TextField
            label="Domain id"
            hint={ID_HINT}
            value={id}
            onChange={(e) => setId(e.target.value)}
            pattern="[a-z0-9][a-z0-9-]{0,59}"
            required
          />
        </div>
        <TextField label="Title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required />
        <TextField
          label="Shared knowledge layers (optional)"
          hint="Comma-separated, up to 5; layers this project may use, for example dss."
          value={layers}
          onChange={(e) => setLayers(e.target.value)}
        />
        {create.isError ? <ErrorMessage error={create.error} scope="inline" /> : null}
        <div>
          <Button type="submit" variant="primary" busy={create.isPending}>
            Create domain and open Build
          </Button>
        </div>
      </form>
    </Card>
  );
}

function CreateProject() {
  const create = useCreateProject();
  const toast = useToast();
  const [id, setId] = useState('');
  const [title, setTitle] = useState('');
  const submit = (ev: FormEvent) => {
    ev.preventDefault();
    create.mutate(
      { id: id.trim(), title: title.trim() },
      {
        onSuccess: () => {
          toast({ type: 'success', title: `Project ${id.trim()} created`, description: 'You are its first admin.' });
          setId('');
          setTitle('');
        },
      },
    );
  };
  return (
    <form onSubmit={submit} className="flex flex-col gap-md">
      <div className="dss-form-grid">
        <TextField
          label="Project id"
          hint={ID_HINT}
          value={id}
          onChange={(e) => setId(e.target.value)}
          pattern="[a-z0-9][a-z0-9-]{0,59}"
          required
        />
        <TextField label="Title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required />
      </div>
      {create.isError ? <ErrorMessage error={create.error} scope="inline" /> : null}
      <div>
        <Button type="submit" size="small" variant="primary" busy={create.isPending}>
          Create project
        </Button>
      </div>
    </form>
  );
}
