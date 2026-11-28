/* Fetch only visible directories. Collapsed descendants never enter the read queue. */
(function (PR, W) {
  "use strict";
  const T = W.fileTree = {}, reads = new Map();
  const parent = path => path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
  T.retry = path => { for (const key of reads.keys()) if (JSON.parse(key)[1] === path) reads.delete(key); };
  T.read = async (scope, expanded, current) => {
    const key = W.key("tree:" + scope), retained = new Set(), entries = new Map(), errors = new Map(), missing = [];
    const read = async path => {
      const cacheKey = JSON.stringify([key, path]); retained.add(cacheKey);
      const cached = reads.get(cacheKey);
      // Do not scan an oversized open directory every poll. Retry explicitly,
      // on reopen, or when the parent's directory metadata shows a change.
      if (cached?.error && cached.stamp === entries.get(path)?.version) throw cached.error;
      const data = await W.api("/tree?" + new URLSearchParams({ path, depth: 1, ...(cached?.version ? { if_version: cached.version } : {}) }));
      if (!current()) return null;
      if (data.unchanged && cached) return cached.entries;
      // Older backends may ignore depth. Never render their unexpanded descendants.
      const children = (data.entries || []).filter(entry => parent(entry.path) === path);
      reads.set(cacheKey, { entries: children, version: data.version });
      return children;
    };
    let children = await read(scope);
    if (!children) return null;
    let pending = children.filter(e => e.kind === "directory" && expanded.has(e.path)).map(e => e.path);
    children.forEach(e => entries.set(e.path, e));
    while (pending.length) {
      // Bound concurrency over SSH. Parents must succeed before children are queued.
      const batch = pending.splice(0, 4);
      const results = await Promise.all(batch.map(async path => {
        try { return { path, children: await read(path) }; }
        catch (error) { return { path, error }; }
      }));
      if (!current()) return null;
      for (const { path, children, error } of results) {
        if (error) {
          reads.delete(JSON.stringify([key, path]));
          if (error.status === 404) { entries.delete(path); missing.push(path); }
          else if ([400, 403, 409, 413].includes(error.status) && !String(error.code || "").startsWith("remote_")) {
            errors.set(path, error.message);
            if (error.status === 413) reads.set(JSON.stringify([key, path]), { error, stamp: entries.get(path)?.version });
          }
          else throw error;
          continue;
        }
        if (!children) return null;
        children.forEach(e => entries.set(e.path, e));
        pending.push(...children.filter(e => e.kind === "directory" && expanded.has(e.path)).map(e => e.path));
      }
    }
    if (!current()) return null;
    for (const cachedKey of reads.keys()) if (!retained.has(cachedKey)) reads.delete(cachedKey);
    for (const path of expanded) {
      if (path === scope || (scope && !path.startsWith(scope + "/"))) continue;
      const owner = parent(path), ownerRead = retained.has(JSON.stringify([key, owner]));
      if (ownerRead && !errors.has(owner) && entries.get(path)?.kind !== "directory") missing.push(path);
    }
    return { entries: [...entries.values()], errors, missing };
  };
})(window.PR, window.PR.workspaces);
