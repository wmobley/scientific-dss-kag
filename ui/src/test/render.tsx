import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, type RenderOptions } from '@testing-library/react';
import type { ReactElement, ReactNode } from 'react';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';
import { axe } from 'vitest-axe';

/** Accessibility check for a rendered page. Colour contrast is skipped: jsdom has no layout or canvas to measure it. */
export function checkA11y(container: Element) {
  return axe(container, { rules: { 'color-contrast': { enabled: false } } });
}

import { ToastProvider } from '@/components/ui/Toast';
import { TooltipProvider } from '@/components/ui/Tooltip';
import { AuthProvider } from '@/lib/auth/AuthProvider';
import type { SignIn } from '@/lib/auth/token-store';
import { routes } from '@/router';

export function testQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
}

/** Render a component inside the providers, without the router's own routes. */
export function renderWithProviders(
  ui: ReactElement,
  {
    signIn = { kind: 'dev', username: 'alice' } as SignIn | null,
    ...options
  }: RenderOptions & { signIn?: SignIn | null } = {},
) {
  const client = testQueryClient();
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <AuthProvider initialSignIn={signIn}>
        <TooltipProvider>
          <ToastProvider>{children}</ToastProvider>
        </TooltipProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
  return render(ui, { wrapper: Wrapper, ...options });
}

/** Render the whole app at a route, with a memory router (the real route table). */
export function renderApp(path: string, { signIn = { kind: 'dev', username: 'alice' } as SignIn | null } = {}) {
  const client = testQueryClient();
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const result = render(
    <QueryClientProvider client={client}>
      <AuthProvider initialSignIn={signIn}>
        <TooltipProvider>
          <ToastProvider>
            <RouterProvider router={router} />
          </ToastProvider>
        </TooltipProvider>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...result, router, client };
}
