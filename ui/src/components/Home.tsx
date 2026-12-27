import { useEffect, useRef, useState } from "react";
import { type Ask, start } from "../api";
import { closest } from "../match";
import type { Ready, RunSummary, Task } from "../types";
import { gameName, modelName, runLabel, runTitle, taskText, taskTitle } from "../words";
import { Composer } from "./Composer";
import { Button } from "./ui/button";
import { Spinner } from "./ui/spinner";

const RANK = { passed: 0, failed: 1, ungraded: 2, stopped: 3, running: 4 };
const GAMES = ["redrunner", "coin-arena"];

export function Home({ tasks, runs, pick, ready, model, onModel }: { tasks: Task[]; runs: RunSummary[]; pick: string | null; ready: Ready | undefined; model: string; onModel: (m: string) => void }) {
  const [text, setText] = useState(""), [note, setNote] = useState(""), [sending, setSending] = useState(false);
  // Lời tự gõ: hỏi lại trước khi chạy. `like` là lỗi có sẵn giống nhất, null là không có lỗi nào giống.
  const [ask, setAsk] = useState<{ like: Task | null } | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const task = tasks.find((t) => t.id === pick), preset = task ? taskText(task.id, task.report) : "";
  useEffect(() => { setText(preset); setNote(""); setAsk(null); }, [preset]);
  const best = runs.filter((r) => r.task === pick && !r.ask && r.turns).sort((a, b) => RANK[a.status] - RANK[b.status] || b.date.localeCompare(a.date))[0];
  const live = runs.filter((r) => r.status === "running");
  const go = async (what: Omit<Ask, "model">) => {
    setSending(true); setNote(""); setAsk(null);
    try { await start({ ...what, model } as Ask); } catch (e) { setNote((e as Error).message); setSending(false); }
  };
  const send = () => {
    if (!text.trim()) { box.current?.focus(); setNote("Hãy mô tả lỗi, hoặc chọn một lỗi ở cột phải."); }
    else if (ready?.problem) setNote(ready.problem);
    else if (task && text === preset) go({ task: task.id });
    else if (text.trim().length < 8) setNote("Hãy viết rõ hơn, ít nhất 8 ký tự.");
    else setAsk({ like: closest(text, tasks) });
  };
  return (
    <div className="home">
      <h1>Game đang lỗi ở đâu?</h1>
      <Composer box={box} rows={3} text={text} label="Mô tả lỗi" placeholder="Tôi muốn sửa lỗi…, mong muốn là…" send="Giao lỗi" sending={sending} ready={ready} model={model} onModel={onModel}
        onText={(t) => { setText(t); setNote(""); setAsk(null); }} onSend={send} />
      <div className="note" role="status">
        {ask?.like ? (
          <div className="ask">
            <p>Có phải lỗi này không: <b>{taskTitle(ask.like.id)}</b>?</p>
            <p className="mid">Lỗi có sẵn thì có test để chấm. Yêu cầu riêng thì không có điểm chấm.</p>
            <div className="actions"><Button size="sm" onClick={() => go({ task: ask.like!.id })}>Đúng, chạy lỗi này</Button><Button size="sm" variant="secondary" onClick={() => setAsk({ like: null })}>Không, chạy yêu cầu riêng</Button></div>
          </div>
        ) : ask ? (
          <div className="ask">
            <p>Bạn muốn chạy yêu cầu này trên game nào?</p>
            <p className="mid">Model nhận bản game không có lỗi cài sẵn. Yêu cầu riêng không có điểm chấm.</p>
            <div className="actions">{GAMES.map((g, i) => <Button key={g} size="sm" variant={i ? "secondary" : undefined} onClick={() => go({ text, game: g })}>{gameName(g)}</Button>)}</div>
          </div>
        ) : note ? <p>{note}</p>
          : live.length ? live.map((r) => <a key={r.key} className="now" href={`#/run/${r.key}`}><Spinner size={13} /><span className="cut">{modelName(r)} đang sửa "{runTitle(r)}"</span><span className="dim">turn {r.turns}</span></a>)
          : best && text === preset && <a className="now" href={`#/replay/${best.key}`}><span className="cut">Phát lại run của {runLabel(best)}</span></a>}
      </div>
    </div>
  );
}
