import { Badge } from "../components/ui/Badge";
import type { TimetableStatus } from "../lib/types";

const map: Record<TimetableStatus, { tone: "green" | "gray" | "amber" | "red" | "blue"; label: string }> = {
  APPROVED: { tone: "green", label: "Approved" },
  DRAFT: { tone: "blue", label: "Draft" },
  GENERATING: { tone: "amber", label: "Generating" },
  INFEASIBLE: { tone: "red", label: "Infeasible" },
  FAILED: { tone: "red", label: "Failed" },
  SUPERSEDED: { tone: "gray", label: "Superseded" },
};
export const StatusBadge = ({ status }: { status: TimetableStatus }) => <Badge tone={map[status].tone}>{map[status].label}</Badge>;
