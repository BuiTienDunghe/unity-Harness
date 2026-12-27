import { ChevronRight, ListChecks, Plus, Search, SlidersHorizontal } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { RunSummary } from "../types";
import { allTurns, gameName, runLabel, statusName, runTitle } from "../words";
import { Mark } from "./Mark";
import { Kbd } from "./ui/kbd";

const PAGES = [["", "Giao lỗi mới", Plus], ["compare", "So sánh kết quả", ListChecks], ["harness", "Harness", SlidersHorizontal]] as const;

function Row({ run: r, on, note }: { run: RunSummary; on: boolean; note?: string }) {
  return (
    <a className="row" href={`#/run/${r.key}`} aria-current={on ? "page" : undefined} title={`${runTitle(r)}\n${statusName(r)}, ${allTurns(r)} turn\n${r.batch}, ${r.task}`}>
      <span className="cut">{runTitle(r)}</span><span className="end">{note && <small>{note}</small>}<Mark run={r} /></span>
    </a>
  );
}

export function Sidebar({ runs, route, current }: { runs: RunSummary[]; route: string; current: string | null }) {
  const [q, setQ] = useState(""), [open, setOpen] = useState<Record<string, boolean>>({});
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const on = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); box.current?.focus(); } };
    addEventListener("keydown", on);
    return () => removeEventListener("keydown", on);
  }, []);
  const words = q.trim().toLowerCase();
  const found = runs.filter((r) => `${runTitle(r)} ${runLabel(r)} ${r.key} ${gameName(r.game)} ${statusName(r)}`.toLowerCase().includes(words));
  const live = found.filter((r) => r.status === "running");
  const size = (r: RunSummary) => runs.filter((x) => runLabel(x) === runLabel(r)).length;
  const groups = new Map<string, RunSummary[]>();
  for (const r of [...found].sort((a, b) => b.date.localeCompare(a.date) || size(b) - size(a) || runLabel(a).localeCompare(runLabel(b)) || a.task.localeCompare(b.task))) if (r.status !== "running") groups.set(runLabel(r), [...(groups.get(runLabel(r)) ?? []), r]);
  return (
    <nav className="side left" aria-label="Các run">
      <p className="brand">Unity Harness</p>
      {PAGES.map(([to, name, Icon]) => <a key={to} className="row" href={`#/${to}`} aria-current={route === to ? "page" : undefined}><Icon size={15} />{name}</a>)}
      <label className="find"><Search size={14} /><input ref={box} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Tìm run" />{!q && <Kbd keys={["mod", "K"]} />}</label>
      <div className="scroll">
        {live.length > 0 && <section className="live"><h3>Đang chạy trên máy</h3>{live.map((r) => <Row key={r.key} run={r} on={current === r.key} note={`turn ${r.turns}`} />)}</section>}
        {[...groups].map(([name, list], i) => {
          const is = !!words || (open[name] ?? (i === 0 || list.some((r) => r.key === current)));
          return (
            <section key={name}>
              <button className="group" aria-expanded={is} onClick={() => setOpen({ ...open, [name]: !is })}><ChevronRight size={12} className="chev" /><span className="cut">{name}</span><span className="end">{list.length}</span></button>
              {is && list.map((r) => <Row key={r.key} run={r} on={current === r.key} note={list.filter((x) => x.task === r.task).length > 1 ? r.batch : undefined} />)}
            </section>
          );
        })}
        {!found.length && <p className="hint">{runs.length ? `Không có run nào khớp "${q}".` : "Chưa đọc được run nào."}</p>}
      </div>
    </nav>
  );
}
