'use client';

import { useEffect, useState } from 'react';

import {
  bootstrapViewer,
  readViewerId,
  storeViewerId,
  type UserSummary,
} from './api';

export function useViewer() {
  const [viewer, setViewer] = useState<UserSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refreshViewer = async () => {
    setLoading(true);
    setError(null);

    try {
      const response = await bootstrapViewer(readViewerId());
      setViewer(response.viewer);
      storeViewerId(response.viewer.id);
    } catch (caughtError) {
      const message =
        caughtError instanceof Error ? caughtError.message : 'Unable to load viewer.';
      setError(message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refreshViewer();
  }, []);

  return {
    viewer,
    loading,
    error,
    refreshViewer,
    setViewer,
  };
}
