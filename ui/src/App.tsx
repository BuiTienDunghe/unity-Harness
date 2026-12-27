import { PanelLeft, PanelRight } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { path, useApi } from "./api";
import { Backdrop } from "./components/Backdrop";
import { Compare } from "./components/Compare";
import { Harness } from "./components/Harness";
import { Home } from "./components/Home";
import { Lightbox } from "./components/Lightbox";
import { RunView } from "./components/RunView";
import { Sidebar } from "./components/Sidebar";
import { Summary } from "./components/Summary";
import { Tasks } from "./components/Tasks";
import { IconButton } from "./components/ui/icon-button";
import { useReplay } from "./replay";
import type { Index, Ready, RunDetail } from "./types";
import { runLabel, runTitle } from "./words";

function useRoute() {
  const read = () => decodeURIComponent(location.hash.replace(/^#\/?/, ""));
  const [route, set] = useState(read);
  useEffect(() => {
    const on = () => set(read());
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  return route;
}
const narrow = () => innerWidth <= 1080;

export function App() {
  const route = useRoute(), home = route === "";
  const replaying = route.startsWith("replay/");
  const key = replaying ? route.slice(7) : route.startsWith("run/") ? route.slice(4) : null;
  // Đọc lại thường xuyên để run vừa bắt đầu từ terminal tự hiện ra
  const index = useApi<Index>("/api/index", (d) => (d.runs.some((r) => r.status === "running") ? 3000 : 6000));
  // Có kết quả rồi harness mới chép các file đã sửa, nên đọc tiếp cho tới khi nó tắt hẳn
  const run = useApi<RunDetail>(key && `/api/runs/${path(key)}`, (d) => (d.status === "running" ? 1500 : d.job?.alive ? 2500 : 0));
  const replay = useReplay(run.data, replaying);
  const [pick, setPick] = useState<string | null>(null);
  const [zoom, setZoom] = useState(false);
  // Hỏi máy chỉ khi có ô nhập trên màn hình
  const ready = useApi<Ready>(home || (key && !replaying && run.data?.kept && run.data.status !== "running") ? "/api/ready" : null, () => 10000).data;
  const [chosen, setModel] = useState(""), model = ready?.models.includes(chosen) ? chosen : ready?.models[0] ?? "";
  // Màn hẹp: hai cột bên mở đè lên. Màn rộng: hai cột bên luôn mở, có nút ẩn.
  const [side, setSide] = useState(() => (narrow() ? { l: false, r: false } : { l: true, r: true }));
  const flip = (k: "l" | "r") => setSide((s) => ({ ...s, [k]: !s[k], ...(narrow() ? { [k === "l" ? "r" : "l"]: false } : {}) }));
  const jump = useCallback((n: number) => {
    if (narrow()) setSide({ l: false, r: false });
    const el = document.getElementById(`turn-${n}`);
    if (!el) return;
    el.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    el.classList.remove("found");
    void el.offsetWidth;
    el.classList.add("found");
  }, []);
  useEffect(() => { setZoom(false); if (narrow()) setSide({ l: false, r: false }); }, [route]);

  // Nền sáng lên một lần khi test vừa chuyển sang pass hết trong lúc đang xem
  const shown = run.data?.steps.slice(0, Math.max(0, replay.n)).filter((t) => t.test).pop()?.test;
  const green = !!shown && shown.p === shown.t;
  const moving = !!replay.doing || run.data?.status === "running";
  const [burst, setBurst] = useState(0), was = useRef({ key: "", green: false });
  useEffect(() => {
    if (key && was.current.key === route && green && !was.current.green && moving) setBurst((b) => b + 1);
    was.current = { key: route, green };
  }, [route, key, green, moving]);

  const runs = index.data?.runs ?? [], tasks = index.data?.tasks ?? [], error = index.error ?? run.error;
  const right = side.r && (key ? !!run.data : home);
  return (
    <>
      <Backdrop home={home} burst={burst} />
      <div className="app" data-left={side.l} data-right={right}>
        {side.l && <Sidebar runs={runs} route={route} current={key} />}
        <main>
          <header className="top">
            <IconButton size="sm" icon={<PanelLeft size={16} />} label="Ẩn hoặc hiện cột trái" aria-expanded={side.l} onClick={() => flip("l")} />
            {run.data && <><h2 className="cut">{runTitle(run.data)}</h2><span className="dim cut">{runLabel(run.data)}</span></>}
            {(key || home) && <span className="end"><IconButton size="sm" icon={<PanelRight size={16} />} label="Ẩn hoặc hiện cột phải" aria-expanded={side.r} onClick={() => flip("r")} /></span>}
          </header>
          {error && <p className="alert" role="alert">{error}</p>}
          {key ? (
            run.data ? <RunView key={route} run={run.data} replay={replay} onZoom={() => setZoom(true)} ready={ready} model={model} onModel={setModel} /> : <div className="fill" />
          ) : route === "harness" ? <Harness /> : route === "compare" ? <Compare runs={runs} /> : <Home tasks={tasks} runs={runs} pick={pick} ready={ready} model={model} onModel={setModel} />}
        </main>
        {right && (run.data && key ? <Summary run={run.data} n={replay.n} onJump={jump} onZoom={() => setZoom(true)} /> : <Tasks tasks={tasks} runs={runs} pick={pick} onPick={setPick} loaded={!!index.data} />)}
      </div>
      {zoom && run.data && <Lightbox task={run.data.task} both={run.data.status === "passed" && replay.n >= run.data.steps.length} onClose={() => setZoom(false)} />}
    </>
  );
}
