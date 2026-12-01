import '@testing-library/jest-dom/vitest';
import { transferableAbortController } from 'node:util';
import * as matchers from 'vitest-axe/matchers';
import { afterAll, afterEach, beforeAll, expect } from 'vitest';

import { server } from './msw/server';

expect.extend(matchers);

// jsdom replaces AbortController with its own, but Node's fetch (which MSW intercepts) accepts only Node's signals. The
// data router creates a Request with a signal on every navigation, so put Node's classes back.
const nodeController = transferableAbortController();
globalThis.AbortController = nodeController.constructor as typeof AbortController;
globalThis.AbortSignal = nodeController.signal.constructor as typeof AbortSignal;

// jsdom gaps that Radix primitives touch.
if (typeof ResizeObserver === 'undefined') {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
}
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {};
if (!Element.prototype.hasPointerCapture) Element.prototype.hasPointerCapture = () => false;
if (!Element.prototype.setPointerCapture) Element.prototype.setPointerCapture = () => {};
if (!Element.prototype.releasePointerCapture) Element.prototype.releasePointerCapture = () => {};
if (!window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList;
}

// The Content Security Policy forbids inline styles. Any test during which a <style> element is added to the document
// fails: that is how a component that would break on the pod is caught here.
let styleObserver: MutationObserver | null = null;
let injected: Element[] = [];
beforeAll(() => {
  styleObserver = new MutationObserver((records) => {
    for (const r of records) {
      r.addedNodes.forEach((n) => {
        if (
          n instanceof Element &&
          (n.tagName === 'STYLE' || (n.tagName === 'LINK' && (n as HTMLLinkElement).rel === 'stylesheet'))
        )
          injected.push(n);
      });
    }
  });
  styleObserver.observe(document.documentElement, { childList: true, subtree: true });
});
afterEach(() => {
  const found = injected;
  injected = [];
  if (found.length)
    throw new Error(
      `A <style> or stylesheet element was injected into the document (${found.length}); the Content Security Policy would block it.`,
    );
});
afterAll(() => styleObserver?.disconnect());

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  window.sessionStorage.clear();
});
afterAll(() => server.close());
