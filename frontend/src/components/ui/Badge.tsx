import clsx from "clsx";
import type { ReactNode } from "react";

type Tone = "green" | "gray" | "amber" | "red" | "blue";
const tones: Record<Tone, string> = {
  green: "bg-brand-50 text-brand-700 ring-brand-200",
  gray: "bg-surface text-muted ring-line",
  amber: "bg-amber-50 text-amber-800 ring-amber-200",
  red: "bg-red-50 text-red-700 ring-red-200",
  blue: "bg-sky-50 text-sky-800 ring-sky-200",
};

export function Badge({ tone = "gray", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={clsx("inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset", tones[tone])}>{children}</span>;
}
