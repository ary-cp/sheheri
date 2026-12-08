/** Pages that open without an accepted notice and on a suspended account: the
 * notice itself, the rules and the grievance page (where a suspension is
 * appealed). Sign-in also opens before the notice: it recovers an account that
 * accepted it already. */
export const LEGAL_ROUTES = ['/privacy', '/terms', '/grievance'];
const BEFORE_CONSENT = [...LEGAL_ROUTES, '/login'];

function matches(list: string[], pathname: string | null | undefined) {
  return Boolean(pathname) && list.some(route => pathname === route || pathname!.startsWith(`${route}/`));
}

export const isLegalRoute = (pathname: string | null | undefined) => matches(LEGAL_ROUTES, pathname);
export const opensBeforeConsent = (pathname: string | null | undefined) => matches(BEFORE_CONSENT, pathname);
