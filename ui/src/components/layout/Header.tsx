import { Menu } from 'lucide-react';
import { Link } from 'react-router-dom';

import taccLogo from '@/assets/tacc-white.png';
import utLogo from '@/assets/utaustin-white.png';
import { useAuth } from '@/lib/auth/useAuth';

/** The TACC chrome: dark 50 px bar, title left, TACC and UT branding centred, the person on the right (MINT's layout). */
export function Header({ onToggleSidebar, sidebarShown }: { onToggleSidebar?: () => void; sidebarShown: boolean }) {
  const { status, me, local, signOut, signInWithTacc } = useAuth();
  return (
    <header className="dss-header">
      <div className="dss-header__left">
        {onToggleSidebar ? (
          <button
            type="button"
            className="dss-icon-button"
            aria-label={sidebarShown ? 'Hide navigation' : 'Show navigation'}
            aria-expanded={sidebarShown}
            onClick={onToggleSidebar}
          >
            <Menu aria-hidden="true" />
          </button>
        ) : null}
        <Link to="/" className="dss-header__title">
          Domain Evidence
        </Link>
      </div>
      <div className="dss-header__brand" aria-label="TACC and The University of Texas at Austin">
        <a href="https://tacc.utexas.edu/" target="_blank" rel="noreferrer" aria-label="TACC (opens in new window)">
          <img src={taccLogo} alt="TACC" />
        </a>
        <span className="branding-seperator" aria-hidden="true" />
        <a href="https://www.utexas.edu/" target="_blank" rel="noreferrer" aria-label="UT Austin (opens in new window)">
          <img src={utLogo} alt="The University of Texas at Austin" />
        </a>
      </div>
      <div className="dss-header__right">
        {me ? (
          <>
            <span className="dss-avatar" aria-hidden="true">
              {me.username.slice(0, 2).toUpperCase()}
            </span>
            <span className="dss-who">{me.username}</span>
            {local ? null : (
              <button type="button" className="dss-chrome-button" onClick={() => void signOut()}>
                Sign Out
              </button>
            )}
          </>
        ) : status === 'signed-out' ? (
          <button type="button" className="dss-chrome-button" onClick={() => void signInWithTacc('/')}>
            Sign In
          </button>
        ) : null}
      </div>
    </header>
  );
}
