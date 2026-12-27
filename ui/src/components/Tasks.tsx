import { useState } from "react";
import type { RunSummary, Task } from "../types";
import { runLabel, taskText, taskTitle } from "../words";
import { Mark } from "./Mark";
import { SegmentedControl } from "./ui/segmented-control";

const SETS = [{ value: "all", label: "Tất cả" }, { value: "multi-place-dev", label: "2–3 chỗ sai" }, { value: "multi-fault-independent", label: "7–10 chỗ sai" }];

/** Cột phải ở trang mở đầu: các lỗi có sẵn, chọn một lỗi để giao. */
export function Tasks({ tasks, runs, pick, onPick, loaded }: { tasks: Task[]; runs: RunSummary[]; pick: string | null; onPick: (id: string | null) => void; loaded: boolean }) {
  const [set, setSet] = useState("all");
  return (
    <aside className="side right" aria-label="Chọn lỗi để giao">
      <header className="aside-head"><h2>Chọn lỗi để giao</h2><p>Mỗi lỗi đều có test để chấm.</p></header>
      <div className="tabs"><SegmentedControl size="sm" fullWidth options={SETS} value={set} onChange={setSet} aria-label="Lọc theo số chỗ sai" /></div>
      <div className="scroll">
        {tasks.filter((t) => set === "all" || t.set === set).map((t) => {
          const mine = runs.filter((r) => r.task === t.id).sort((a, b) => b.date.localeCompare(a.date)), on = pick === t.id, ok = mine.filter((r) => r.status === "passed").length;
          return (
            <div key={t.id} className="task" data-on={on}>
              <button onClick={() => onPick(on ? null : t.id)} aria-expanded={on}>
                <span className="cut">{taskTitle(t.id)}</span><small><code>{t.id}</code>{t.faults} chỗ sai trong project</small>
              </button>
              {on && (
                <div className="more">
                  <p>{taskText(t.id, t.report)}</p>
                  {mine.length > 0 ? <><h3>{ok ? `${ok} trên ${mine.length} run thành công` : `${mine.length} run, chưa run nào thành công`}</h3>{mine.slice(0, 5).map((r) => <a key={r.key} className="row" href={`#/run/${r.key}`}><span className="cut">{runLabel(r)}</span><span className="end"><Mark run={r} /></span></a>)}{mine.length > 5 && <a className="row dim" href="#/compare">Xem cả {mine.length} run</a>}</> : <p className="dim">Chưa có run nào.</p>}
                </div>
              )}
            </div>
          );
        })}
        {loaded && !tasks.length && <p className="hint">Không tìm thấy lỗi nào. Kiểm tra thư mục tasks trong repo.</p>}
      </div>
    </aside>
  );
}
