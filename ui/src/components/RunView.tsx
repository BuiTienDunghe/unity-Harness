import { Brain, ChevronRight, CornerLeftUp, FileText, FlaskConical, Pencil, Search } from "lucide-react";
import { memo, useEffect, useLayoutEffect, useRef, useState } from "react";
import { path, post, start, useApi } from "../api";
import { peek } from "../edits";
import type { Replay } from "../replay";
import type { Live, Note, Ready, RunDetail, TestResult, ToolCall, Turn } from "../types";
import { allTime, allTurns, base, CLIPS, noteName, statusName, taskText, testName, time } from "../words";
import { Composer } from "./Composer";
import { LiveTurn } from "./LiveTurn";
import { Delta, Diff, Fold, Prose } from "./Parts";
import { Button } from "./ui/button";
import { Spinner } from "./ui/spinner";

/** Mọi lần sửa trong một turn gộp thành một thẻ, mỗi file một dòng. */
function Edits({ calls }: { calls: ToolCall[] }) {
  const files = new Map<string, ToolCall[]>();
  for (const c of calls) files.set(c.file, [...(files.get(c.file) ?? []), c]);
  const sum = (l: ToolCall[], k: "add" | "del") => l.reduce((a, c) => a + (c.ok === false ? 0 : c.edit?.[k] ?? 0), 0);
  return (
    <div className="card">
      {[...files].map(([f, l]) => {
        const p = l.length === 1 && l[0].ok !== false ? peek(l[0]) : null, bad = l.filter((c) => c.ok === false).length;
        return (
          <details key={f} className="fold edit">
            <summary title={f}>
              <Pencil size={14} className="dim" /><b>{base(f)}</b>
              <span className="cut peek">{p ? <>{p.from && <>{p.from}<i> → </i></>}<em>{p.to}</em></> : bad === l.length ? "lệnh sửa không khớp file" : `${l.length} chỗ`}</span>
              <span className="end">{bad > 0 && bad < l.length && <span className="bad">{bad} lệnh hỏng</span>}<Delta add={sum(l, "add")} del={sum(l, "del")} /><ChevronRight size={13} className="chev" /></span>
            </summary>
            {l.map((c, i) => <div key={i}>{c.edit && <Diff call={c} />}{c.ok === false && <pre>{c.out}</pre>}</div>)}
          </details>
        );
      })}
    </div>
  );
}

/** Kết quả test là bước ngoặt của run, nên nói thành câu và so với lần trước. */
function Tests({ call, before }: { call: ToolCall; before: TestResult | null }) {
  const r = call.test;
  if (!r) return <div className="card test"><FlaskConical size={16} className="dim" /><div><p>{call.ok === null ? "Unity đang chạy test" : "Test không chạy được"}</p>{call.out && <pre>{call.out}</pre>}</div></div>;
  if (r.p === r.t) return <div className="verdict"><h3>Pass hết {r.t} test</h3>{before && before.p < r.p && <p>Trước lần sửa này mới pass {before.p}.</p>}</div>;
  const gap = before ? r.p - before.p : 0;
  return (
    <div className="card test">
      <FlaskConical size={16} className="dim" />
      <div>
        <p><b>{r.p}/{r.t}</b> pass{before && <span className="mid">{gap > 0 ? `, thêm ${gap} so với lần trước` : gap < 0 ? `, mất ${-gap} so với lần trước` : ", chưa khá hơn"}</span>}</p>
        <p className="mid">Còn fail: {r.f.slice(0, 3).map((n) => testName(n).toLowerCase()).join("; ")}{r.f.length > 3 && ` và ${r.f.length - 3} test khác`}</p>
      </div>
    </div>
  );
}

const said = (n: Note) => (n.kind === "compile_check" ? `${noteName(n.kind)}, ${n.text ? "có lỗi" : "không lỗi"}` : noteName(n.kind));

/** Việc harness làm sau turn này, gộp thành một dòng. */
function Helped({ notes }: { notes: Note[] }) {
  if (!notes.length) return null;
  const names = [...new Set(notes.map(said))], long = notes.filter((n) => n.text);
  const label = <>Harness {names.join(", ")}</>;
  if (!long.length) return <p className="line ov">{label}</p>;
  return <Fold className="line ov" label={label}>{long.length === 1 ? <pre>{long[0].text}</pre> : <div className="list">{long.map((n, i) => <Fold key={i} label={`Harness ${said(n)}`}><pre>{n.text}</pre></Fold>)}</div>}</Fold>;
}

/** Câu cuối của phần suy nghĩ: thường là việc model định làm. Dùng khi model không viết lời nào. */
function gist(think: string) {
  const last = think.split(/\n+/).map((x) => x.trim()).filter((x) => x.length > 12).pop() ?? think.trim();
  const parts = last.split(/(?<=[.!?:])\s+/);
  let out = parts.pop() ?? "";
  while (parts.length && out.length < 60) out = `${parts.pop()} ${out}`;
  return out;
}

const TurnBlock = memo(function TurnBlock({ turn: t, before }: { turn: Turn; before: TestResult | null }) {
  const by = (n: string) => t.calls.filter((c) => c.tool === n), reads = by("Read"), finds = by("Search"), edits = by("Edit");
  const known = new Set(["Read", "Search", "Edit", "run_tests"]), rest = t.calls.filter((c) => !known.has(c.tool));
  const [say, ...more] = t.say.split(/\n\n(?=## )/);
  const parts = [t.sec != null ? `Nghĩ ${time(t.sec)}` : "Suy nghĩ", reads.length && `đọc ${reads.length} file`, finds.length && `tìm ${finds.length} lần`, rest.length && `gọi ${rest.length} tool khác`].filter(Boolean).join(", ");
  const state = t.notes.find((n) => n.kind === "state_block");
  return (
    <section className="turn" id={`turn-${t.n}`} aria-label={`Turn ${t.n}`}>
      <Fold className="line" icon={<Brain size={15} />} label={parts}>
        <div className="list">
          {state && <Fold className="ov" label="Harness nhắc project đang ở trạng thái nào"><pre>{state.text}</pre></Fold>}
          {t.think && <Fold icon={<Brain size={14} />} label="Suy nghĩ của model"><pre>{t.think}</pre></Fold>}
          {[...reads, ...finds, ...rest].map((c, i) => (
            <Fold key={i} icon={c.tool === "Search" ? <Search size={14} /> : <FileText size={14} />} label={c.tool === "Read" ? <>Đọc <span className="mono">{base(c.file)}</span></> : c.tool === "Search" ? <>Tìm <span className="mono">{c.query}</span></> : `${c.tool} ${base(c.file) || c.query}`}><pre>{c.out || "Chưa có kết quả."}</pre></Fold>
          ))}
        </div>
      </Fold>
      {say ? <div className="say"><Prose text={say} /></div> : t.think && <p className="gist" title="Model không viết lời nào ở turn này. Đây là đoạn cuối phần suy nghĩ.">{gist(t.think)}</p>}
      {more.length > 0 && <Fold className="line" icon={<FileText size={15} />} label="Đọc hết phần tóm tắt của model"><pre>{more.join("\n\n")}</pre></Fold>}
      {edits.length > 0 && <Edits calls={edits} />}
      {by("run_tests").map((c, i) => <Tests key={i} call={c} before={before} />)}
      <Helped notes={t.notes.filter((n) => n.kind !== "state_block")} />
    </section>
  );
});

function Result({ run, onZoom }: { run: RunDetail; onZoom: () => void }) {
  const count = (tool: string) => run.steps.reduce((a, t) => a + t.calls.filter((c) => c.tool === tool).length, 0);
  const files = new Set(run.steps.flatMap((t) => t.calls.filter((c) => c.tool === "Edit" && c.ok).map((c) => c.file))).size;
  const many = run.rounds.of > 1;
  return (
    <section className="result">
      <h3 className={run.status === "passed" ? "good" : undefined}>{statusName(run)}</h3>
      {run.job?.error && <pre className="error">{run.job.error}</pre>}
      <p>
        {!run.steps.length ? "Run dừng trước khi model làm được turn nào." : files ? `Model đã đổi ${files} file${many ? " trong round cuối" : ""}.` : `Model đọc ${count("Read")} lần, tìm ${count("Search")} lần nhưng chưa đổi file nào.`}
        {run.status === "ungraded" && (run.graded ? " Log không có điểm chấm cuối." : " Yêu cầu riêng không có điểm chấm, hãy đọc phần đã sửa.")}{!run.graded && run.last && run.last.p < run.last.t && ` Có ${run.last.t - run.last.p} test cũ của game đang fail, có thể do chính điều bạn yêu cầu.`}{run.status === "stopped" && run.steps.length > 0 && " Run dừng ở đây nên không có điểm chấm."}
        {run.after && run.graded && (run.status === "passed" || run.status === "failed") && " Điểm này chấm lỗi gốc, không chấm lời nhắn tiếp của bạn."}
        {many && run.rounds.turns != null && ` Harness cho model làm lại ${run.rounds.of} round, log chỉ giữ round cuối.`}
      </p>
      <dl>
        {run.first && run.last && <><dt>Test model thấy</dt><dd>{run.first.p}/{run.first.t} lúc đầu, {run.last.p}/{run.last.t} lúc cuối</dd></>}
        {run.hidden && <><dt>Test ẩn để chấm</dt><dd>{run.hidden.p}/{run.hidden.t}</dd></>}
        <dt>Số turn{many && " của mọi round"}</dt><dd>{allTurns(run)}</dd>
        <dt>Tổng thời gian</dt><dd>{time(allTime(run))}</dd>
      </dl>
      <div className="actions">
        <Button size="sm" onClick={() => (location.hash = "/")}>Giao lỗi khác</Button>
        {CLIPS[run.task] && <Button size="sm" variant="secondary" onClick={onZoom}>Xem game</Button>}
        {run.steps.length > 0 && <Button size="sm" variant="secondary" onClick={() => (location.hash = `/replay/${run.key}`)}>Phát lại</Button>}
      </div>
    </section>
  );
}

/** Ô nhắn tiếp: run mới bắt đầu từ các file mà run này để lại. */
function Next({ run, ready, model, onModel }: { run: RunDetail; ready: Ready | undefined; model: string; onModel: (m: string) => void }) {
  const [text, setText] = useState(""), [note, setNote] = useState(""), [sending, setSending] = useState(false);
  const send = async () => {
    if (text.trim().length < 8) { setNote("Hãy viết rõ hơn, ít nhất 8 ký tự."); return; }
    if (ready?.problem) { setNote(ready.problem); return; }
    setSending(true); setNote("");
    try { await start({ text, after: run.key, model }); } catch (e) { setNote((e as Error).message); setSending(false); }
  };
  return (
    <div className="next">
      {note && <p role="alert">{note}</p>}
      <Composer rows={1} text={text} label="Nhắn tiếp cho model" placeholder="Nhắn tiếp, model làm trên bản vừa sửa" send="Nhắn tiếp" sending={sending} ready={ready} model={model} onModel={onModel} onText={(t) => { setText(t); setNote(""); }} onSend={send} />
    </div>
  );
}

/** Việc đang diễn ra, nói theo thứ nhìn thấy được trong log. */
function doingNow(run: RunDetail, live: Live | null) {
  if (run.job?.stopping) return "Đang dừng, đợi Unity đóng";
  if (run.job?.stage === "setup") return "Đang chép project và mở Unity, thường mất 1 đến 3 phút";
  if (run.job?.stage === "grade") return "Model đã dừng, Unity đang chạy test để chấm";
  if (live?.tool) return `Model đang viết lệnh ${live.tool}`;
  if (live) return live.say ? "Model đang viết" : "Model đang nghĩ";
  return run.steps.length ? "Đang chờ kết quả từ tool và model" : "Model đang đọc đề bài";
}

/** Dòng trạng thái của run đang chạy. Chỉ run do app bắt đầu mới có nút dừng. */
function Running({ run, live }: { run: RunDetail; live: Live | null }) {
  const [asked, setAsked] = useState(0), [late, setLate] = useState(false), [error, setError] = useState("");
  const stopping = !!run.job?.stopping || asked > 0;
  // Harness cần thời gian đóng Unity; quá 40 giây thì cho tắt hẳn
  useEffect(() => { if (!stopping) return; const t = setTimeout(() => setLate(true), 40000); return () => clearTimeout(t); }, [stopping]);
  const stop = async (now: boolean) => {
    setAsked((n) => n + 1); setError("");
    try { await post("/api/stop", { key: run.key, now }); } catch (e) { setAsked(0); setError((e as Error).message); }
  };
  return (
    <div className="status" role="status">
      <Spinner size={13} /><span className="cut">{error || (stopping ? "Đang dừng, đợi Unity đóng" : doingNow(run, live))}</span>
      <span className="end dim">{run.steps.length > 0 && `turn ${run.steps.length + (live ? 1 : 0)}`}</span>
      {run.job && (late ? <Button size="sm" variant="secondary" onClick={() => stop(true)}>Tắt hẳn</Button> : <Button size="sm" variant="secondary" disabled={stopping} onClick={() => stop(false)}>Dừng</Button>)}
    </div>
  );
}

type Props = { run: RunDetail; replay: Replay; onZoom: () => void; ready: Ready | undefined; model: string; onModel: (m: string) => void };

export function RunView({ run, replay, onZoom, ready, model, onModel }: Props) {
  const box = useRef<HTMLDivElement>(null), stick = useRef(true);
  const { n, doing } = replay, live = run.status === "running", next = run.steps[n];
  const said = useApi<Live | null>(live ? `/api/live/${path(run.key)}` : null, () => 500).data;
  // Tệp chữ trực tiếp có thể còn của turn trước, nên chỉ nhận đúng turn kế tiếp
  const now = live && said && said.turn === run.steps.length + 1 && run.job?.stage !== "grade" ? said : null;
  // Theo cuối trang, trừ khi người dùng đã cuộn lên
  const follow = !!doing || live;
  useLayoutEffect(() => { const b = box.current; if (b && follow && stick.current) b.scrollTop = b.scrollHeight; });
  useEffect(() => {
    const b = box.current, inner = b?.firstElementChild;
    if (!b || !inner || !follow) return;
    const o = new ResizeObserver(() => { if (stick.current) b.scrollTop = b.scrollHeight; });
    o.observe(inner);
    return () => o.disconnect();
  }, [follow]);
  const done = !doing && !live && n >= run.steps.length;
  const think = next && replay.part ? next.think.slice(0, Math.ceil(next.think.length * replay.part)).slice(-420) : "";
  const sent = [["Hướng dẫn làm việc", run.system], [run.ask ? "Yêu cầu của bạn, kèm hướng dẫn chung" : "Mô tả lỗi, bản gốc tiếng Anh", run.prompt], ["Những gì đã thử ở round trước", run.record], [run.first ? `Kết quả test lúc đầu: ${run.first.p}/${run.first.t} pass` : "Kết quả test lúc đầu", run.pretest], ["Điểm khác với các vật cùng loại", run.peers]].filter((x) => x[1]);
  let last = run.first;
  return (
    <>
      <div className="stage" ref={box} onScroll={(e) => { const b = e.currentTarget; stick.current = b.scrollHeight - b.scrollTop - b.clientHeight < 80; }}>
        <div className="chat" data-moving={follow}>
          {run.after && <a className="line before" href={`#/run/${run.after}`}><CornerLeftUp size={14} />Nhắn tiếp từ run trước, trên các file run đó đã sửa</a>}
          <div className="me">{run.ask || taskText(run.task, run.report)}</div>
          {n >= 0 && sent.length > 0 && (
            <section className="turn" id="turn-0" aria-label="Giao bài">
              <Fold className="line ov" label={`Harness giao bài cho model, gồm ${sent.length} phần`}><div className="list">{sent.map(([k, v]) => <Fold key={k} label={k}><pre>{v}</pre></Fold>)}</div></Fold>
            </section>
          )}
          {run.steps.slice(0, Math.max(0, n)).map((t) => { const before = last; if (t.test) last = t.test; return <TurnBlock key={t.n} turn={t} before={before} />; })}
          {think && <div className="thinking"><p>{think}</p></div>}
          {now && <LiveTurn key={now.turn} live={now} />}
          {done && <Result run={run} onZoom={onZoom} />}
        </div>
      </div>
      {doing ? (
        <div className="status" role="status">
          <Spinner size={13} /><span className="cut">{doing}</span>
          <span className="end dim">phát lại nhanh, turn {Math.min(run.steps.length, Math.max(0, n) + 1)}</span>
          <Button size="sm" variant="secondary" onClick={replay.stop}>Dừng</Button>
        </div>
      ) : live ? <Running run={run} live={now} /> : done && run.kept && <Next run={run} ready={ready} model={model} onModel={onModel} />}
    </>
  );
}
