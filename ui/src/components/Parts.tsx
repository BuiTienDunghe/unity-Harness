import { ChevronRight } from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";
import type { ToolCall } from "../types";

const LazyDiff = lazy(() => import("./Diff"));
export const Diff = ({ call }: { call: ToolCall }) => (
  <Suspense fallback={<div className="diff-wait" style={{ height: 24 + 20 * (call.edit!.add + call.edit!.del) }} />}><LazyDiff call={call} /></Suspense>
);

export const Delta = ({ add, del }: { add: number; del: number }) => (
  <span className="delta">{add > 0 && <span className="good">+{add}</span>}{del > 0 && <span className="bad">−{del}</span>}</span>
);

/** Một dòng, bấm để mở. */
export function Fold({ icon, label, aside, open, className = "", children }: { icon?: ReactNode; label: ReactNode; aside?: ReactNode; open?: boolean; className?: string; children: ReactNode }) {
  return (
    <details className={`fold ${className}`} open={open}>
      <summary>{icon}<span className="cut">{label}</span><ChevronRight size={13} className="chev" />{aside != null && <span className="end dim">{aside}</span>}</summary>
      {children}
    </details>
  );
}

/** `mã` và **đậm** trong một đoạn; trong chữ đậm có thể có mã. */
const marks = (text: string): ReactNode[] =>
  text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/).map((s, k) => (s.startsWith("**") && s.length > 4 ? <b key={k}>{marks(s.slice(2, -2))}</b> : s.startsWith("`") && s.length > 2 ? <code key={k}>{s.slice(1, -1)}</code> : s));

/** Chữ của model: chỉ hiểu `mã` và **đậm**, phần còn lại để nguyên. */
export const Prose = ({ text }: { text: string }) => <>{text.split(/\n{2,}/).map((p, i) => <p key={i}>{marks(p)}</p>)}</>;

/** Một khung hình game, cắt bỏ phần chữ chú thích của bản quay. */
export const Clip = ({ task, kind }: { task: string; kind: "before" | "after" }) => (
  <div className="clip"><video src={`/clips/${task}/${kind}.mp4`} poster={`/clips/${task}/${kind}.jpg`} autoPlay muted loop playsInline aria-label={kind === "before" ? "Game trước khi sửa" : "Game sau khi sửa"} /></div>
);
