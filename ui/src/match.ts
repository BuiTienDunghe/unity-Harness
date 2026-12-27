import type { Task } from "./types";
import { taskText, taskTitle } from "./words";

/** Cách nói khác của từng lỗi, để nhận ra lỗi khi người dùng gõ theo ý mình. */
const ALSO: Record<string, string> = {
  "mp-dev-01": "chết xong đứng yên không hiện màn hình kết thúc game over end screen thua",
  "mp-dev-02": "gai chông bẫy nhọn spike trap chạm đụng dẫm rơi vào không chết vẫn sống bất tử nhân vật",
  "mp-dev-03": "quái địch enemy chạm đánh cắn không mất máu không trừ máu sát thương damage",
  "mp-dev-04": "quái địch enemy đánh nhanh dồn dập liên tục không nghỉ cooldown hồi chiêu chết ngay",
  "mp-dev-05": "mở vào game lỗi ngay từ đầu điểm luôn bằng 0 score không tăng",
  "mp-dev-06": "chơi lại ván mới restart reset thua không về từ đầu",
  "mp-dev-07": "đòn mạnh damage lớn lại hồi tăng máu vượt quá tối đa không chết",
  "mp-dev-08": "tốc độ chạy không nhanh dần tăng tốc đồng xu coin không nhặt ăn được",
};
const plain = (s: string) => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d");
const words = (s: string) => new Set(plain(s).match(/[a-z0-9]+/g) ?? []);
const COMMON = words("game tôi muốn là bị của và thì mà các một có cho khi lại đang sửa lỗi giúp hãy với này đó nên phải ra vào the a is it to of");

/** Lỗi có sẵn giống lời gõ nhất, hoặc null. Từ càng hiếm trong danh sách thì càng nặng. */
export function closest(text: string, tasks: Task[]): Task | null {
  const said = [...words(text)].filter((w) => !COMMON.has(w));
  const docs = tasks.filter((t) => ALSO[t.id]).map((t) => ({ t, w: words(`${taskTitle(t.id)} ${taskText(t.id, t.report)} ${t.report} ${ALSO[t.id]}`) }));
  if (said.length < 2 || !docs.length) return null;
  const weight = (w: string) => Math.log(1 + docs.length / (1 + docs.filter((d) => d.w.has(w)).length));
  const all = said.reduce((a, w) => a + weight(w), 0);
  const scored = docs.map((d) => { const hit = said.filter((w) => d.w.has(w)); return { t: d.t, n: hit.length, s: hit.reduce((a, w) => a + weight(w), 0) / all }; }).sort((a, b) => b.s - a.s);
  return scored[0].n >= 2 && scored[0].s >= 0.55 ? scored[0].t : null;
}
