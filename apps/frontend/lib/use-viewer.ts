'use client';

import { useViewerContext } from './viewer-context';

/**
 * Viewer state hook (Task 1 · cookie auth).
 * Now proxies to the global ViewerContext to prevent redundant fetches
 * on every page navigation.
 */
export function useViewer() {
  const context = useViewerContext();
  
  return {
    viewer: context.viewer,
    loading: context.loading,
    error: context.error,
    status: context.status,
    notice: context.notice,
    dismissNotice: context.dismissNotice,
    refreshViewer: context.refreshViewer,
    setViewer: context.setViewer,
    previous: context.previous,
    acceptConsent: context.acceptConsent,
  };
}
