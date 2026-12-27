import { useEffect, useState } from "react";

async function get(url: string, signal: AbortSignal): Promise<string> {
  const r = await fetch(url, { signal });
  if (!r.ok) {
    if (r.status === 404) throw new Error("Không có dữ liệu này trong log.");
    const body = await r.json().catch(() => null);
    throw new Error(body?.error ?? `Server trả lỗi ${r.status}.`);
  }
  return r.text();
}

/** Đọc một địa chỉ của server; `every` (ms) là khoảng đọc lại, 0 là chỉ đọc một lần. */
export function useApi<T>(url: string | null, every: (data: T) => number = () => 0) {
  const [state, set] = useState<{ url: string | null; data?: T; error?: string }>({ url });
  useEffect(() => {
    if (!url) return;
    const stop = new AbortController();
    let timer = 0, last = "";
    let data: T | undefined;
    const load = async () => {
      let wait = 5000;
      try {
        const body = await get(url, stop.signal);
        // Log chưa đổi thì giữ nguyên dữ liệu cũ, để màn hình không vẽ lại
        if (body !== last) { last = body; data = JSON.parse(body) as T; }
        const now = data!;
        set((s) => (s.url === url && s.data === now && !s.error ? s : { url, data: now }));
        wait = every(now);
      } catch (e) {
        if (stop.signal.aborted) return;
        const lost = e instanceof TypeError;
        set((s) => ({ url, data: s.url === url ? s.data : undefined, error: lost ? "Mất kết nối với server. App tự thử lại sau 5 giây." : (e as Error).message }));
        if (!lost) return;
      }
      if (wait) timer = window.setTimeout(load, wait);
    };
    load();
    return () => {
      stop.abort();
      clearTimeout(timer);
    };
    // `every` chỉ phụ thuộc vào dữ liệu trả về
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);
  return state.url === url ? state : { url };
}

/** Gửi một lệnh cho server. Lỗi trả về là câu để hiện cho người dùng. */
export async function post<T>(url: string, body: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new Error("Mất kết nối với server. Kiểm tra server còn chạy không.");
  }
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error(data?.error ?? `Server trả lỗi ${r.status}.`);
  return data as T;
}

export const path = (key: string) => key.split("/").map(encodeURIComponent).join("/");
export type Ask = { model: string } & ({ task: string } | { text: string; game: string } | { text: string; after: string });
/** Bắt đầu một run rồi mở nó. */
export async function start(ask: Ask) {
  const { key } = await post<{ key: string }>("/api/start", ask);
  location.hash = `/run/${key}`;
}
