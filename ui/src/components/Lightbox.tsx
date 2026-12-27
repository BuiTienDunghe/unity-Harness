import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { CLIPS } from "../words";
import { Clip } from "./Parts";

/** Xem game cỡ lớn trên nền tối, chuyển giữa trước và sau khi sửa. */
export function Lightbox({ task, both, onClose }: { task: string; both: boolean; onClose: () => void }) {
  const box = useRef<HTMLDialogElement>(null), [at, setAt] = useState(0);
  const text = CLIPS[task], shots = both ? (["before", "after"] as const) : (["before"] as const), kind = shots[at];
  const step = (d: number) => setAt((x) => Math.min(shots.length - 1, Math.max(0, x + d)));
  useEffect(() => { box.current?.showModal(); }, []);
  return (
    <dialog ref={box} className="lightbox" aria-label="Xem game" onClose={onClose} onClick={(e) => e.target === e.currentTarget && box.current?.close()}
      onKeyDown={(e) => { if (e.key === "ArrowRight") step(1); if (e.key === "ArrowLeft") step(-1); }}>
      <button className="shut" onClick={() => box.current?.close()} aria-label="Đóng"><X size={20} /></button>
      <figure>
        <Clip key={kind} task={task} kind={kind} />
        <figcaption><b>{kind === "before" ? "Trước khi sửa" : "Sau khi sửa"}</b>{text[kind]}</figcaption>
      </figure>
      {both && (
        <div className="pager">
          <button onClick={() => step(-1)} disabled={at === 0} aria-label="Hình trước"><ChevronLeft size={18} /></button>
          <span>{at + 1} / {shots.length}</span>
          <button onClick={() => step(1)} disabled={at === shots.length - 1} aria-label="Hình sau"><ChevronRight size={18} /></button>
        </div>
      )}
    </dialog>
  );
}
