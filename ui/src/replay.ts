import { useCallback, useEffect, useState } from "react";
import type { RunDetail } from "./types";

export type Replay = {
  /** Số lượt đang hiện; -1 là chưa giao bài cho model */
  n: number;
  /** Việc đang diễn ra, null khi không phát lại */
  doing: string | null;
  /** Phần suy nghĩ của lượt kế tiếp đã phát tới đâu, 0 tới 1 */
  part: number;
  stop: () => void;
};

/** Phát lại một lần chạy đã lưu, nhanh hơn thật. Không gọi model. */
export function useReplay(run: RunDetail | undefined, on: boolean): Replay {
  const [state, set] = useState<{ id: string; n: number; doing: string | null; part: number }>({ id: "", n: -1, doing: null, part: 0 });
  const [stopped, setStopped] = useState<string | null>(null);
  const id = run && on ? run.key : "";
  useEffect(() => {
    if (!run || !id) { setStopped(null); return; }
    if (stopped === id) return;
    let live = true;
    const wait = (ms: number) => new Promise<void>((ok) => setTimeout(ok, ms));
    const put = (n: number, doing: string | null, part = 0) => { if (live) set({ id, n, doing, part }); };
    (async () => {
      const total = run.first?.t;
      for (const s of ["Đang chép project ra chỗ riêng", "Đang mở Unity", total ? `Unity đang chạy ${total} test` : "Unity đang chạy test"]) {
        put(-1, s);
        await wait(800);
        if (!live) return;
      }
      for (let i = 0; i < run.steps.length; i++) {
        const t = run.steps[i];
        const sec = t.sec ?? t.think.length / 80;
        const frames = Math.ceil(Math.min(3600, Math.max(500, sec * 60)) / 80);
        for (let k = 1; k <= frames; k++) {
          put(i, "Model đang nghĩ", k / frames);
          await wait(80);
          if (!live) return;
        }
        if (t.calls.some((c) => c.tool === "run_tests")) {
          put(i, "Unity đang chạy test trên bản vừa sửa", 1);
          await wait(900);
          if (!live) return;
        }
        put(i + 1, "Harness đang gửi kết quả cho model");
        await wait(420);
        if (!live) return;
      }
      put(run.steps.length, null);
    })();
    return () => { live = false; };
    // Log đã xong không đổi nội dung, nên khoá là đủ
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, stopped]);
  const stop = useCallback(() => setStopped(id), [id]);
  const all = run?.steps.length ?? 0;
  if (!id || stopped === id) return { n: stopped === id && id ? state.n : all, doing: null, part: 0, stop };
  return state.id === id ? { ...state, stop } : { n: -1, doing: "Đang chuẩn bị", part: 0, stop };
}
