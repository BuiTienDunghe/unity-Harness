import { Check, ChevronRight, Maximize2, X } from "lucide-react";
import { useRef } from "react";
import type { RunDetail } from "../types";
import { base, CLIPS, noteName, num, testName, time, upper } from "../words";
import { Clip, Delta, Fold } from "./Parts";

type Props = { run: RunDetail; n: number; onJump: (n: number) => void; onZoom: () => void };

/** Cột phải khi xem một run: mọi thứ trên một bảng, bấm dòng nào thì chat tới đó. */
export function Summary({ run, n, onJump, onZoom }: Props) {
  const steps = run.steps.slice(0, Math.max(0, n)), done = n >= run.steps.length;
  const seen = steps.filter((t) => t.test).pop(), now = n < 0 ? null : seen?.test ?? run.first;
  const names = run.names.length ? run.names : now?.f ?? [], bad = new Set(now?.f), was = new Set(run.first?.f);
  // Báo cáo không nêu đủ tên test fail thì không được coi phần còn lại là đã pass
  const lost = now ? now.t - now.p - bad.size : 0;
  const fixed = lost ? [] : names.filter((x) => !bad.has(x) && was.has(x)), rest = names.filter((x) => !bad.has(x) && (lost > 0 || !was.has(x)));

  const files = new Map<string, { add: number; del: number; at: number[] }>();
  for (const t of steps) for (const c of t.calls) if (c.tool === "Edit" && c.ok && c.edit) {
    const f = files.get(c.file) ?? { add: 0, del: 0, at: [] };
    files.set(c.file, { add: f.add + c.edit.add, del: f.del + c.edit.del, at: [...new Set([...f.at, t.n])] });
  }
  const kinds = new Map<string, number[]>();
  if (n >= 0 && run.first) kinds.set("pretest", [0]);
  if (n >= 0 && run.peers) kinds.set("consistency", [0]);
  for (const t of steps) for (const x of t.notes) kinds.set(x.kind, [...(kinds.get(x.kind) ?? []), t.n]);
  const helps = [...kinds].sort((a, b) => b[1].length - a[1].length), times = helps.reduce((a, [, l]) => a + l.length, 0);
  const timed = steps.filter((t) => t.sec != null), last = steps.at(-1);

  // Bấm nhiều lần thì đi lần lượt qua từng chỗ
  const turn = useRef<Record<string, number>>({});
  const walk = (id: string, at: number[]) => { const all = [...new Set(at)], i = (turn.current[id] ?? -1) + 1; turn.current[id] = i; onJump(all[i % all.length]); };
  const help = ([k, at]: [string, number[]]) => <button key={k} className="item go" onClick={() => walk(k, at)}><span className="cut">{upper(noteName(k))}</span><span className="end num">{at.length}</span></button>;

  return (
    <aside className="side right" aria-label="Tóm tắt run">
      <div className="scroll pane">
        {CLIPS[run.task] && (
          <button className="shot" onClick={onZoom} aria-label="Mở hình game cỡ lớn"><Clip task={run.task} kind={done && run.status === "passed" ? "after" : "before"} /><span><Maximize2 size={13} />{done && run.status === "passed" ? "Xem trước và sau khi sửa" : "Xem game đang lỗi"}</span></button>
        )}
        <section>
          <h3>Test</h3>
          {now ? <p className="big" key={`${now.p}/${now.t}`}><b>{now.p}/{now.t}</b> pass{was.size > 0 && seen && <small>lúc đầu {run.first!.p}/{run.first!.t}</small>}</p> : <p className="dim">{n < 0 ? "Chưa chạy." : "Log chưa có kết quả test."}</p>}
          {names.filter((x) => bad.has(x)).map((x) => <p key={x} className="item" title={x}><X size={14} className="bad" /><span className="cut">{testName(x)}</span></p>)}
          {fixed.map((x) => <p key={x} className="item" title={x}><Check size={14} className="good" /><span className="cut">{testName(x)}</span><span className="end dim">vừa sửa được</span></p>)}
          {rest.length > 0 && <Fold className="quiet" label={lost ? `${rest.length} test chưa rõ, trong đó ${lost} test fail` : `${rest.length} test khác vẫn pass`}>{rest.map((x) => <p key={x} className="item dim" title={x}><span className="cut">{testName(x)}</span></p>)}</Fold>}
        </section>
        <section>
          <h3>File đã đổi{files.size > 0 && <span className="num">{files.size}</span>}</h3>
          {[...files].map(([f, x]) => <button key={f} className="item go" title={f} onClick={() => walk(f, x.at)}><span className="cut mono">{base(f)}</span><span className="end"><Delta add={x.add} del={x.del} /></span></button>)}
          {!files.size && <p className="dim">Chưa đổi file nào.</p>}
        </section>
        <section className="ov">
          <h3>Harness đã giúp{times > 0 && <span className="count">{times} lần</span>}</h3>
          {helps.slice(0, 5).map(help)}
          {helps.length > 5 && <Fold className="quiet" label={`${helps.length - 5} việc khác`}>{helps.slice(5).map(help)}</Fold>}
          {!helps.length && <p className="dim">Chưa làm gì.</p>}
        </section>
        <section>
          <h3>Model</h3>
          <dl>
            <dt>Turn{run.rounds.of > 1 && " trong round này"}</dt><dd>{steps.length}</dd>
            {timed.length > 0 && <><dt>Thời gian nghĩ</dt><dd>{time(timed.reduce((a, t) => a + t.sec!, 0))}</dd></>}
            {last?.ctx != null && <><dt>Context</dt><dd>{num(last.ctx)} token</dd></>}
          </dl>
        </section>
      </div>
      <p className="foot"><ChevronRight size={12} />Bấm một dòng để tới đúng chỗ trong chat</p>
    </aside>
  );
}
