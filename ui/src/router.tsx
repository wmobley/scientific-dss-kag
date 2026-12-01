import { lazy, Suspense } from 'react';
import { createBrowserRouter, createRoutesFromElements, Route } from 'react-router-dom';

import { Skeleton } from '@/components/ui/Skeleton';
import { APP_BASE } from '@/lib/auth/callback';

import { HomeRoute, RedirectToAsk, Root } from './App';
import { AskPage } from './pages/AskPage';
import { DomainLayout } from './pages/DomainLayout';
import { NotFoundPage } from './pages/StatePages';

// Pages a member rarely or never needs load on demand.
const ExplorePage = lazy(() => import('./pages/ExplorePage'));
const ExplorationPage = lazy(() => import('./pages/ExplorationPage'));
const ReviewPage = lazy(() => import('./pages/ReviewPage'));
const BuildPage = lazy(() => import('./pages/BuildPage'));
const MembersPage = lazy(() => import('./pages/MembersPage'));
const ManagePage = lazy(() => import('./pages/ManagePage'));

const lazily = (node: React.ReactNode) => <Suspense fallback={<Skeleton lines={4} />}>{node}</Suspense>;

/** The page routes, all under /app (docs/design/2026-12-01-react-interface.md). A data router, so editors can block navigation with unsaved edits. */
export const routes = createRoutesFromElements(
  <Route element={<Root />}>
    <Route path="/" element={<HomeRoute />} />
    <Route path="/domains/:id" element={<DomainLayout />}>
      <Route index element={<RedirectToAsk />} />
      <Route path="ask" element={<AskPage />} />
      <Route path="explore" element={lazily(<ExplorePage />)} />
      <Route path="explore/:eid" element={lazily(<ExplorationPage />)} />
      <Route path="review" element={lazily(<ReviewPage />)} />
      <Route path="build" element={lazily(<BuildPage />)} />
    </Route>
    <Route path="/projects/:pid/members" element={lazily(<MembersPage />)} />
    <Route path="/manage" element={lazily(<ManagePage />)} />
    <Route path="*" element={<NotFoundPage />} />
  </Route>,
);

export function makeRouter() {
  return createBrowserRouter(routes, { basename: APP_BASE });
}
