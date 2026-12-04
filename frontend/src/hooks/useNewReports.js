import { useEffect, useState } from "react";
import { load, save } from "../lib/storage";
import { useApp } from "../context/AppContext";

const KEY = "patra-reports-seen-ws"; // { [workspaceId]: timestamp (ms) of the newest report already seen }
const POLL_MS = 45000;
const ts = (r) => Date.parse(r.created_at) || 0;

/** How many reports of the ACTIVE workspace were saved since the user last opened the Reports page. */
export default function useNewReports(routeName) {
  const { reports, reportsLoaded, refreshReports, activeWorkspaceId } = useApp();
  const [seenMap, setSeenMap] = useState(() => load(KEY, {}));
  const seen = seenMap[activeWorkspaceId] ?? null;

  // refresh on every page change (a chat may have just saved a report), on focus, and every 45 s
  useEffect(() => { refreshReports().catch(() => {}); }, [routeName, refreshReports]);
  useEffect(() => {
    const run = () => refreshReports().catch(() => {}); // offline or signed out: keep the last count
    const id = setInterval(run, POLL_MS);
    window.addEventListener("focus", run);
    return () => { clearInterval(id); window.removeEventListener("focus", run); };
  }, [refreshReports]);

  const newest = reports.reduce((m, r) => Math.max(m, ts(r)), 0);

  // First visit to a workspace: what already exists counts as seen.
  // Opening the Reports page marks everything in that workspace as seen.
  useEffect(() => {
    if (!reportsLoaded) return;
    if (seen === null || (routeName === "reports" && newest > seen)) {
      const next = Math.max(newest, seen ?? 0, 1);
      setSeenMap((m) => {
        const updated = { ...m, [activeWorkspaceId]: next };
        save(KEY, updated);
        return updated;
      });
    }
  }, [reportsLoaded, seen, newest, routeName, activeWorkspaceId]);

  return seen === null ? 0 : reports.filter((r) => ts(r) > seen).length;
}