import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "./api";
import type { TimetableSummary } from "./types";

const VIEWABLE = new Set(["DRAFT", "APPROVED", "SUPERSEDED"]);

/** Which stored timetable the page shows: ?tt=ID, else the approved one (or, with preferDraft, the newest draft first), else the other. */
export function useTimetableChoice(opts: { preferDraft?: boolean } = {}) {
  const [params, setParams] = useSearchParams();
  const list = useQuery({ queryKey: ["timetables"], queryFn: api.timetables });
  const usable: TimetableSummary[] = (list.data ?? []).filter((t) => VIEWABLE.has(t.status));
  const wanted = Number(params.get("tt"));
  const order = opts.preferDraft ? ["DRAFT", "APPROVED"] : ["APPROVED", "DRAFT"];
  const chosen = usable.find((t) => t.id === wanted) ?? usable.find((t) => t.status === order[0]) ?? usable.find((t) => t.status === order[1]) ?? usable[0] ?? null;
  const select = (id: number) => setParams((p) => { const n = new URLSearchParams(p); n.set("tt", String(id)); return n; }, { replace: true });
  return { list, usable, chosen, select, params, setParams };
}
