import type { ToolCall } from "./types";

/** Tóm tắt một lần sửa thành một dòng, để không phải mở diff mới hiểu. */
export function peek(call: ToolCall): { from?: string; to: string } | null {
  const e = call.edit;
  if (!e) return null;
  const old = e.old.split("\n").map((l) => l.trim()), now = e.new.split("\n").map((l) => l.trim());
  const count = (l: string[]) => l.reduce((m, x) => m.set(x, (m.get(x) ?? 0) + 1), new Map<string, number>());
  const left = count(old), right = count(now);
  const gone = old.filter((l) => { const n = right.get(l) ?? 0; if (n) right.set(l, n - 1); return !n && l; });
  const come = now.filter((l) => { const n = left.get(l) ?? 0; if (n) left.set(l, n - 1); return !n && l; });
  if (gone.length === 1 && come.length === 1) {
    // Cùng một trường: chỉ nêu giá trị đổi từ gì sang gì
    const a = gone[0].match(/^([\w.]+):\s*(.+)$/), b = come[0].match(/^([\w.]+):\s*(.+)$/);
    if (a && b && a[1] === b[1]) return { from: `${a[1]}: ${a[2]}`, to: b[2] };
    return { from: gone[0], to: come[0] };
  }
  if (come.length) return { to: `+ ${come.find((l) => l.length > 2) ?? come[0]}` };
  return gone.length ? { to: `− ${gone.find((l) => l.length > 2) ?? gone[0]}` } : null;
}
