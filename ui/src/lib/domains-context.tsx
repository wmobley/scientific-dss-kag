import { createContext, useContext, type ReactNode } from 'react';

import type { DomainSummary } from './api-types';

const DomainsContext = createContext<DomainSummary[] | null>(null);

export function DomainsProvider({ domains, children }: { domains: DomainSummary[]; children: ReactNode }) {
  return <DomainsContext.Provider value={domains}>{children}</DomainsContext.Provider>;
}

/** The signed-in person's domains, loaded once by the root route. */
export function useDomainList(): DomainSummary[] {
  const v = useContext(DomainsContext);
  if (!v) throw new Error('useDomainList must be used inside the app root');
  return v;
}
