import { ArrowDown, ArrowUp } from "lucide-react";
import { useState } from "react";
import type { RunSummary } from "../types";
import { allTime, allTurns, runLabel, runTitle, statusName, time } from "../words";

const COLS: { name: string; of: (r: RunSummary) => string | number }[] = [
  { name: "Lỗi", of: (r) => runTitle(r) },
  { name: "Kết quả", of: (r) => statusName(r) },
  { name: "Test lúc đầu", of: (r) => (r.first ? r.first.p / r.first.t : -1) },
  { name: "Lúc cuối", of: (r) => (r.last ? r.last.p / r.last.t : -1) },
  { name: "Turn", of: allTurns },
  { name: "Thời gian", of: allTime },
];

export function Compare({ runs }: { runs: RunSummary[] }) {
  const [pick, setPick] = useState(""), [sort, setSort] = useState<[number, 1 | -1] | null>(null);
  const size = (r: RunSummary) => runs.filter((x) => runLabel(x) === runLabel(r)).length;
  const byDate = [...runs].sort((a, b) => b.date.localeCompare(a.date) || size(b) - size(a) || runLabel(a).localeCompare(runLabel(b)) || a.task.localeCompare(b.task));
  const groups = [...new Set(byDate.map(runLabel))], list = byDate.filter((r) => !pick || runLabel(r) === pick);
  if (sort) list.sort((a, b) => { const x = COLS[sort[0]].of(a), y = COLS[sort[0]].of(b); return sort[1] * (typeof x === "string" ? x.localeCompare(y as string, "vi") : x - (y as number)); });
  // Mỗi nhóm có model hoặc cấu hình riêng, nên không cộng chung thành một tỉ lệ
  const total = (g: string) => {
    const mine = runs.filter((r) => runLabel(r) === g), graded = mine.filter((r) => r.status === "passed" || r.status === "failed");
    return { ok: graded.filter((r) => r.status === "passed").length, of: graded.length, rest: mine.length - graded.length };
  };
  const score = (t: RunSummary["first"]) => (t ? `${t.p}/${t.t}` : "không có");
  return (
    <div className="stage">
      <div className="page wide">
        <h1>So sánh kết quả</h1>
        <p className="mid">Mỗi nhóm là một model trong một ngày. Bấm một nhóm để chỉ xem run của nhóm đó.</p>
        <div className="groups" role="group" aria-label="Nhóm run">
          {groups.map((g) => { const t = total(g); return (
            <button key={g} aria-pressed={pick === g} onClick={() => setPick(pick === g ? "" : g)}>
              <span className="cut">{g}</span><span><b>{t.of ? `${t.ok}/${t.of}` : "0"}</b> run thành công{t.rest > 0 && <span className="dim">, {t.rest} run chưa chấm</span>}</span>
            </button>); })}
        </div>
        <table>
          <thead><tr>{COLS.map((c, i) => <th key={c.name} aria-sort={sort?.[0] === i ? (sort[1] > 0 ? "ascending" : "descending") : undefined}><button onClick={() => setSort(sort?.[0] === i ? (sort[1] > 0 ? [i, -1] : null) : [i, 1])}>{c.name}{sort?.[0] === i && (sort[1] > 0 ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}</button></th>)}</tr></thead>
          <tbody>{list.map((r) => (
            <tr key={r.key} onClick={() => (location.hash = `/run/${r.key}`)}>
              <td><a href={`#/run/${r.key}`}>{runTitle(r)}</a><small>{r.task}, {pick ? r.batch : runLabel(r)}</small></td>
              <td className={r.status === "failed" ? "bad" : r.status === "passed" ? "good" : "dim"}>{statusName(r)}</td>
              <td>{score(r.first)}</td><td>{score(r.last)}</td><td>{allTurns(r)}</td><td>{time(allTime(r))}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </div>
  );
}
