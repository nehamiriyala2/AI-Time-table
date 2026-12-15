import { Construction } from "lucide-react";
import { useLocation } from "react-router-dom";
import { Card, PageHeader } from "../components/ui/Card";
import { NAV } from "../nav";

export function ComingSoon() {
  const { pathname } = useLocation();
  const item = NAV.find((n) => n.to === pathname);
  return (
    <>
      <PageHeader title={item?.label ?? "Page not found"} />
      <Card className="flex flex-col items-center gap-3 px-6 py-16 text-center">
        <span className="grid size-12 place-items-center rounded-full bg-amber-50 text-amber-700"><Construction className="size-6" aria-hidden /></span>
        <p className="font-semibold">{item ? "This module is not built yet" : "We couldn't find that page"}</p>
        {item?.needs && (
          <p className="max-w-lg text-sm text-muted">Backend API still required: <code className="rounded bg-surface px-1.5 py-0.5 text-xs">{item.needs}</code></p>
        )}
        {item && <p className="max-w-lg text-sm text-muted">It will be built in a later increment. No placeholder data is shown.</p>}
      </Card>
    </>
  );
}
