/** Plain-language meaning of the solver status the backend returns. Never claims more than the solver proved. */
export function solverLabel(status: string | null | undefined): { text: string; tone: "green" | "blue" | "red" | "amber" | "gray"; detail: string } {
  switch (status) {
    case "OPTIMAL": return { text: "Proven optimal", tone: "green", detail: "The solver proved no better timetable exists under the configured preferences." };
    case "FEASIBLE": return { text: "Valid, not proven optimal", tone: "blue", detail: "A valid timetable was found within the time limit; a better one may exist." };
    case "INFEASIBLE": return { text: "Impossible with this setup", tone: "red", detail: "The requirements cannot all be met together." };
    case "NOT_RUN": return { text: "Not run", tone: "red", detail: "Checks before solving found requirements that cannot be met, so the solver was not started." };
    case "UNKNOWN": return { text: "No answer in time", tone: "amber", detail: "The solver found neither a timetable nor a proof of impossibility within the time limit." };
    case "MODEL_INVALID": case "ERROR": return { text: "Solver error", tone: "red", detail: "The solver reported an error. Nothing was saved." };
    default: return { text: status ?? "Unknown", tone: "gray", detail: "" };
  }
}

export const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
