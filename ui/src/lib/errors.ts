/**
 * What to tell a person for each error code the service sends (service_api.py and explorer.py raise every error with a
 * `code`). Unknown codes fall back to the server's own message, which is already written for people.
 */
import { ApiError } from './api';

export interface Explained {
  title: string;
  message: string;
  /** A short hint on what to do next, when the code implies one. */
  action?: string;
  reasons: string[];
}

const BY_CODE: Record<string, (e: ApiError) => Omit<Explained, 'reasons'>> = {
  daily_limit: (e) => ({
    title: 'Daily limit reached',
    message: e.message,
    action: /in-depth/i.test(e.message) ? 'Plain mode still works today.' : 'The limit resets at midnight UTC.',
  }),
  busy: () => ({
    title: 'Still working',
    message: 'Several requests are already running for you.',
    action: 'Wait for one to finish, then try again.',
  }),
  quota: (e) => ({ title: 'Limit reached', message: e.message }),
  index_not_ready: () => ({
    title: 'Search index not ready',
    message: "This domain's passage vectors have not been prepared yet.",
    action: 'A project admin needs to prepare them before the domain can answer questions.',
  }),
  search_unavailable: () => ({
    title: 'Search models are starting',
    message: 'The search models could not be reached.',
    action: 'After a restart the first question takes about a minute. Try again shortly.',
  }),
  models_unavailable: () => ({
    title: 'Answer model unavailable',
    message: 'The answer model could not be reached.',
    action: 'Try again in a few minutes.',
  }),
  not_ready: (e) => ({ title: 'Not ready to publish', message: e.message }),
  not_retryable: (e) => ({ title: 'Cannot retry', message: e.message }),
  not_pdf: () => ({ title: 'Not a PDF', message: 'Only PDF files can be uploaded.' }),
  too_large: () => ({ title: 'Too large', message: 'The upload is larger than this service accepts.' }),
  cross_site: () => ({ title: 'Blocked', message: 'The request came from another site and was refused.' }),
  not_found: () => ({
    title: 'Not found',
    message: 'This item does not exist, or you are not a member of its project.',
    action: 'Pick a domain from the sidebar.',
  }),
  not_allowed: (e) => ({ title: 'Not allowed', message: e.message }),
  exists: (e) => ({ title: 'Already exists', message: e.message }),
  invalid: (e) => ({ title: 'Not accepted', message: e.message }),
  http_401: () => ({
    title: 'Signed out',
    message: 'Your sign-in is no longer valid.',
    action: 'Sign in again to continue.',
  }),
  http_403: () => ({ title: 'Not allowed', message: 'Your role in this project does not allow that.' }),
  http_422: (e) => ({ title: 'Not accepted', message: e.message }),
};

export function explain(error: unknown): Explained {
  if (error instanceof ApiError) {
    const known = BY_CODE[error.code];
    const base = known ? known(error) : { title: 'Something went wrong', message: error.message };
    return { ...base, reasons: error.reasons };
  }
  if (error instanceof TypeError) {
    return {
      title: 'No connection',
      message: 'The service could not be reached.',
      action: 'Check your connection and try again.',
      reasons: [],
    };
  }
  return {
    title: 'Something went wrong',
    message: error instanceof Error ? error.message : String(error),
    reasons: [],
  };
}
