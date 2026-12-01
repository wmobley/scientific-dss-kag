import clsx from 'clsx';
import { ClipboardCheck, Database, ListTree, MessageCircleQuestion, Users, Wrench } from 'lucide-react';
import { NavLink, useParams } from 'react-router-dom';

import type { DomainSummary, Role } from '@/lib/api-types';
import { useAuth } from '@/lib/auth/useAuth';

const RANK: Record<Role, number> = { member: 0, reviewer: 1, admin: 2 };

export function allows(role: Role | undefined, needed: Role): boolean {
  return role !== undefined && RANK[role] >= RANK[needed];
}

/**
 * Domains first (grouped by project when there is more than one), each with a status dot and its full title; the work
 * pages of the open domain nest under it, shown only when the person's role allows them.
 */
export function Sidebar({
  domains,
  collapsed,
  open,
  onNavigate,
}: {
  domains: DomainSummary[];
  collapsed: boolean;
  open: boolean;
  onNavigate?: () => void;
}) {
  const { id: currentId } = useParams();
  const { isAdminOf, me } = useAuth();
  const projects = [...new Set(domains.map((d) => d.project_id))];
  const grouped = projects.length > 1;

  return (
    <aside
      id="navigation"
      className={clsx('dss-sidebar', collapsed && 'dss-sidebar--collapsed', open && 'dss-sidebar--open')}
      aria-label="Domains and work"
    >
      <nav className="dss-nav">
        {grouped ? null : <p className="dss-nav__caption">Domains</p>}
        {domains.length === 0 ? <p className="dss-nav__empty dss-small">None yet</p> : null}
        {projects.map((project) => (
          <div key={project} className="dss-nav">
            {grouped ? <p className="dss-nav__caption">{project}</p> : null}
            {domains
              .filter((d) => d.project_id === project)
              .map((d) => {
                const current = d.id === currentId;
                return (
                  <div key={d.id}>
                    <NavLink
                      to={`/domains/${encodeURIComponent(d.id)}/ask`}
                      className={clsx('dss-nav__item', current && 'dss-nav__item--active')}
                      title={`${d.title} (${d.status})`}
                      onClick={onNavigate}
                      aria-current={current ? 'location' : undefined}
                    >
                      <span
                        className={clsx('dss-dot', d.status === 'published' ? 'dss-dot--published' : 'dss-dot--draft')}
                        aria-hidden="true"
                      />
                      <span className="dss-nav__label">{d.title}</span>
                      <span className="dss-visually-hidden">, {d.status}</span>
                    </NavLink>
                    {current && !collapsed ? (
                      <div className="dss-nav__sub">
                        <Item
                          to={`/domains/${d.id}/ask`}
                          icon={<MessageCircleQuestion aria-hidden="true" />}
                          label="Ask"
                          onNavigate={onNavigate}
                        />
                        <Item
                          to={`/domains/${d.id}/explore`}
                          icon={<ListTree aria-hidden="true" />}
                          label="Explore"
                          onNavigate={onNavigate}
                        />
                        {allows(d.role, 'reviewer') ? (
                          <Item
                            to={`/domains/${d.id}/review`}
                            icon={<ClipboardCheck aria-hidden="true" />}
                            label="Review questions"
                            onNavigate={onNavigate}
                          />
                        ) : null}
                        {allows(d.role, 'reviewer') ? (
                          <Item
                            to={`/domains/${d.id}/build`}
                            icon={<Wrench aria-hidden="true" />}
                            label="Build domain"
                            onNavigate={onNavigate}
                          />
                        ) : null}
                        {isAdminOf(d.project_id) ? (
                          <Item
                            to={`/projects/${d.project_id}/members`}
                            icon={<Users aria-hidden="true" />}
                            label="Members"
                            onNavigate={onNavigate}
                          />
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                );
              })}
          </div>
        ))}
        {me?.can_create_projects || Object.values(me?.projects ?? {}).includes('admin') ? (
          <>
            <div className="dss-separator" />
            <Item
              to="/manage"
              icon={<Database aria-hidden="true" />}
              label="Projects and domains"
              onNavigate={onNavigate}
            />
          </>
        ) : null}
      </nav>
    </aside>
  );
}

function Item({
  to,
  icon,
  label,
  onNavigate,
}: {
  to: string;
  icon: React.ReactNode;
  label: string;
  onNavigate?: () => void;
}) {
  return (
    <NavLink to={to} className="dss-nav__item" onClick={onNavigate}>
      {icon}
      <span className="dss-nav__label">{label}</span>
    </NavLink>
  );
}
