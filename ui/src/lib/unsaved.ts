import { useEffect } from 'react';
import { useBlocker } from 'react-router-dom';

/** Ask before leaving (in the app or by reload) while an editor holds unsaved edits. */
export function useUnsavedGuard(dirty: boolean, message = 'You have unsaved edits. Leave without saving?') {
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (blocker.state === 'blocked') {
      if (window.confirm(message)) blocker.proceed();
      else blocker.reset();
    }
  }, [blocker, message]);
  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);
}
