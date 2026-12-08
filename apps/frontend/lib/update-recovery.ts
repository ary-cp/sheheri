// After a deploy, a tab that was already open still runs the old version of the
// app, whose page files are gone from the server: moving to another page then
// fails with a ChunkLoadError and showed "Kuch toot gaya: Loading chunk 636
// failed". Loading the page again gets the new version.

const KEY = 'sheheri-chunk-reload';

export function isChunkError(error: unknown): boolean {
  const e = error as { name?: string; message?: string } | null | undefined;
  if (!e) return false;
  return e.name === 'ChunkLoadError'
    || /Loading (CSS )?chunk [\w-]+ failed|Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module/i.test(e.message ?? '');
}

/** Load the page again, once per page and quarter of a minute. False when it
 * just did (the files are really missing, not replaced: no reload loop), or
 * when the browser keeps no session storage to remember that in. */
export function reloadForNewVersion(): boolean {
  try {
    const last = JSON.parse(window.sessionStorage.getItem(KEY) ?? 'null');
    if (last && last.path === window.location.pathname && Date.now() - last.at < 15000) return false;
    window.sessionStorage.setItem(KEY, JSON.stringify({ path: window.location.pathname, at: Date.now() }));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
}
