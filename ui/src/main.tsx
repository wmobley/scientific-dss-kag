import { QueryClientProvider } from '@tanstack/react-query';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { RouterProvider } from 'react-router-dom';

import { ToastProvider } from './components/ui/Toast';
import { TooltipProvider } from './components/ui/Tooltip';
import { AuthProvider } from './lib/auth/AuthProvider';
import { finishCallback, handleCallback, isCallbackUrl } from './lib/auth/callback';
import { makeQueryClient } from './lib/queries/client';
import { makeRouter } from './router';
import './styles/globals.css';

// Tapis returns to /oauth2/callback with the token in the fragment. Handle it before anything renders, so StrictMode's
// double effects cannot read the one-time state twice and the token never stays in the address bar.
if (isCallbackUrl()) finishCallback(handleCallback());

const queryClient = makeQueryClient();
const router = makeRouter();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <TooltipProvider>
          <ToastProvider>
            <RouterProvider router={router} />
          </ToastProvider>
        </TooltipProvider>
      </AuthProvider>
    </QueryClientProvider>
  </StrictMode>,
);
