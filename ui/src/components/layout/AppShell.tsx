import { useEffect, useState, type ReactNode } from 'react';
import { useLocation } from 'react-router-dom';

import type { DomainSummary } from '@/lib/api-types';

import { Footer } from './Footer';
import { Header } from './Header';
import { Sidebar } from './Sidebar';

/**
 * MINT's AppShell: header, a row with the sidebar and the scrolling main, footer. On narrow screens the sidebar is a
 * drawer that closes after navigating.
 */
export function AppShell({ domains, children }: { domains: DomainSummary[] | null; children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false);
  const [open, setOpen] = useState(false);
  const location = useLocation();
  useEffect(() => setOpen(false), [location.pathname]);
  const narrow = () => window.matchMedia('(max-width: 900px)').matches;

  return (
    <div className="dss-shell">
      <a href="#main" className="dss-skip">
        Skip to content
      </a>
      <Header
        sidebarShown={domains !== null && (narrow() ? open : !collapsed)}
        onToggleSidebar={domains ? () => (narrow() ? setOpen((o) => !o) : setCollapsed((c) => !c)) : undefined}
      />
      <div className="dss-body">
        {domains ? (
          <Sidebar domains={domains} collapsed={collapsed} open={open} onNavigate={() => setOpen(false)} />
        ) : null}
        <main id="main" className="dss-main" tabIndex={-1}>
          <div className="dss-page">{children}</div>
        </main>
      </div>
      <Footer />
    </div>
  );
}
