import clsx from "clsx";
import type { HTMLAttributes, TdHTMLAttributes, ThHTMLAttributes } from "react";

export const Table = ({ className, ...p }: HTMLAttributes<HTMLTableElement>) =>
  <div className="overflow-x-auto"><table className={clsx("w-full border-collapse text-left text-sm", className)} {...p} /></div>;
export const Th = ({ className, ...p }: ThHTMLAttributes<HTMLTableCellElement>) =>
  <th scope="col" className={clsx("whitespace-nowrap border-b border-line bg-surface px-4 py-3 text-xs font-semibold uppercase tracking-wide text-muted", className)} {...p} />;
export const Td = ({ className, ...p }: TdHTMLAttributes<HTMLTableCellElement>) =>
  <td className={clsx("border-b border-line px-4 py-3 align-middle", className)} {...p} />;
export const Tr = ({ className, ...p }: HTMLAttributes<HTMLTableRowElement>) =>
  <tr className={clsx("transition-colors hover:bg-brand-50/40", className)} {...p} />;
