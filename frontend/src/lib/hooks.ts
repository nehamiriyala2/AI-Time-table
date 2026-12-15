import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";

export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => { const id = setTimeout(() => setV(value), ms); return () => clearTimeout(id); }, [value, ms]);
  return v;
}

/** Refresh everything that can depend on subjects/classes/sections data. */
export function useInvalidateStructure() {
  const qc = useQueryClient();
  return () => {
    for (const k of ["subjects", "years", "classes", "sections", "dashboard", "teachers"]) qc.invalidateQueries({ queryKey: [k] });
  };
}

export const useYears = () => useQuery({ queryKey: ["years"], queryFn: api.years });
