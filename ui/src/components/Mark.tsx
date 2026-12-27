import { Check, CircleDashed, X } from "lucide-react";
import type { RunSummary } from "../types";
import { statusName } from "../words";
import { Spinner } from "./ui/spinner";

export function Mark({ run }: { run: Pick<RunSummary, "status" | "exit" | "graded" | "job"> }) {
  const label = statusName(run);
  if (run.status === "running") return <Spinner size={13} label={label} />;
  const Icon = run.status === "passed" ? Check : run.status === "failed" ? X : CircleDashed;
  return <Icon size={14} className={run.status === "failed" ? "bad" : "dim"} role="img" aria-label={label} />;
}
