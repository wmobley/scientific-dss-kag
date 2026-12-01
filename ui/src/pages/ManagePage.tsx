import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';

import { PageTitle } from '@/components/common/PageTitle';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { SelectField, TextField } from '@/components/ui/Field';
import { ErrorMessage, Message } from '@/components/ui/Message';
import { useToast } from '@/components/ui/Toast';
import { useAuth } from '@/lib/auth/useAuth';
import { useCreateDomain, useCreateProject } from '@/lib/queries/domains';

const ID_HINT = 'lowercase letters, digits and hyphens, up to 60 characters';

/** The admin surfaces the old page lacked: create a project (service-wide creators) and create a domain (project admins). */
export default function ManagePage() {
  const { me } = useAuth();
  const adminProjects = Object.entries(me?.projects ?? {})
    .filter(([, role]) => role === 'admin')
    .map(([id]) => id);
  return (
    <>
      <PageTitle
        text="Projects and domains"
        lede="A project groups people; a domain is one review paper and the papers it cites. Domains start as drafts and become visible to members when published."
      />
      {me?.can_create_projects ? <CreateProject /> : null}
      {adminProjects.length ? (
        <CreateDomain projects={adminProjects} />
      ) : (
        <Message type="info">You are not an admin of any project, so you cannot create domains.</Message>
      )}
    </>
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
    <Card title="Create a project">
      <form onSubmit={submit} className="dss-form-row">
        <TextField
          label="Project id"
          hint={ID_HINT}
          value={id}
          onChange={(e) => setId(e.target.value)}
          pattern="[a-z0-9][a-z0-9-]{0,59}"
          required
        />
        <TextField label="Title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required />
        <Button type="submit" variant="primary" busy={create.isPending}>
          Create project
        </Button>
      </form>
      {create.isError ? <ErrorMessage error={create.error} scope="inline" /> : null}
    </Card>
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
          toast({
            type: 'success',
            title: `Domain ${title.trim()} created`,
            description: 'Upload its papers under Build.',
          });
          navigate(`/domains/${encodeURIComponent(domainId)}/build`);
        },
      },
    );
  };
  return (
    <Card
      title="Create a domain"
      description="The domain is a draft until you publish it; reviewers and admins see it meanwhile."
    >
      <form onSubmit={submit} className="flex flex-col gap-sm">
        <div className="dss-form-row">
          <SelectField label="Project" value={project} onChange={(e) => setProject(e.target.value)}>
            {projects.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </SelectField>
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
          label="Shared knowledge layers (optional, comma-separated, up to 5)"
          hint="Layers this project may use, for example dss."
          value={layers}
          onChange={(e) => setLayers(e.target.value)}
        />
        {create.isError ? <ErrorMessage error={create.error} scope="inline" /> : null}
        <div>
          <Button type="submit" variant="primary" busy={create.isPending}>
            Create domain
          </Button>
        </div>
      </form>
    </Card>
  );
}
