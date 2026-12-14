// Viz 12.6 asks for a hosted deployment timestamp on every non-local hostname,
// including file: embeds. A saved export has no deployment record.
export function fetch(input, options) {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.origin === location.origin && url.pathname.endsWith("/api/deploy-viz-metadata")) {
    return Promise.resolve(Response.json(null, {status: 404}));
  }
  return globalThis.fetch(input, options);
}

// Viz 12.6 mounts BrowserRouter even with globalNavigation disabled. It keeps
// its own route state, so discard writes only inside the esbuild viewer bundle.
const viewerHistory = {pushState() {}, replaceState() {}, go() {}};
export {viewerHistory as "window.history"};
