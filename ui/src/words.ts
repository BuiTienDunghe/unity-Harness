import type { HarnessInfo, RunSummary } from "./types";

/** Tên và mô tả tiếng Việt cho các lỗi đã biết. Lỗi lạ hiện mã và mô tả gốc. */
const TASKS: Record<string, [string, string]> = {
  "mp-dev-01": ["Chết xong không có gì xảy ra", "Nhân vật chết thì game đứng yên, màn kết thúc không hiện ra."],
  "mp-dev-02": ["Gai không giết nhân vật", "Gai không giết nhân vật. Tôi muốn chạm vào gai là chết."],
  "mp-dev-03": ["Quái đánh mà không mất máu", "Quái tới sát và đứng lên người chơi, nhưng máu không bao giờ giảm."],
  "mp-dev-04": ["Quái đánh liên tục", "Quái chạm vào là đánh liên tục, không chờ một giây mỗi đòn, nên người chơi chết gần như ngay."],
  "mp-dev-05": ["Game hỏng từ giây đầu", "Game hỏng ngay từ giây đầu: vừa mở đã báo lỗi và điểm luôn bằng 0."],
  "mp-dev-06": ["Chơi lại không về từ đầu", "Bấm chơi lại sau khi thua thì không có một ván mới đúng nghĩa."],
  "mp-dev-07": ["Đòn mạnh lại làm tăng máu", "Đòn đánh rất mạnh lại làm người chơi nhiều máu hơn mức tối đa. Đúng ra phải chết."],
  "mp-dev-08": ["Không tăng tốc, mất một xu", "Có hai chỗ sai: nhân vật không chạy nhanh dần, và một đồng xu không nhặt được."],
  "mf-ca-7": ["Bảy lỗi trong một bản game", "Bản game này có bảy lỗi riêng. Sửa giúp tôi cả bảy."],
  "mf-rr-10": ["Mười lỗi trong một bản game", "Bản game này có mười lỗi riêng. Sửa giúp tôi cả mười."],
};
export const taskTitle = (id: string) => TASKS[id]?.[0] ?? id;
export const taskText = (id: string, report: string) => TASKS[id]?.[1] ?? report;

const GAMES: Record<string, string> = { redrunner: "RedRunner", "coin-arena": "Coin Arena" };
export const gameName = (g: string) => GAMES[g] ?? g;

const TESTS: Record<string, string> = {
  ConfigLoadsFromScene: "Cấu hình nạp đúng từ scene",
  CoinTouchedByPlayerAddsScore: "Chạm đồng xu thì cộng điểm",
  FarCoinIsNotCollected: "Đồng xu ở xa không bị nhặt",
  EnemyHitDealsDamage: "Quái đánh trúng thì mất máu",
  EnemyRespectsCooldown: "Quái chờ giữa hai đòn đánh",
  HealthNeverNegative: "Máu không xuống dưới 0",
  CollectingTargetCoinsWins: "Đủ xu thì thắng",
  DeadEnemyCannotAttack: "Quái chết không đánh nữa",
  Run_StartsAtRunSpeedAndAccelerates: "Chạy đúng tốc độ rồi tăng dần",
  Jump_ReachesDesignHeight: "Nhảy đúng độ cao",
  Jump_OnlyFromGround: "Chỉ nhảy được từ mặt đất",
  Fall_BelowLevelKills: "Rơi khỏi màn thì chết",
  Death_OpensEndScreenAfterDelay: "Chết xong mới mở màn kết thúc",
  Restart_RestoresRun: "Chơi lại thì về trạng thái đầu",
  Restart_AfterLongRunIsClean: "Chơi lại sau khi chạy xa",
  Hazards_KillOnContact: "Chạm gai thì chết",
  Coins_CollectedOnce: "Mỗi xu chỉ nhặt một lần",
  Chests_DropCoins: "Rương rơi ra xu",
  ChestCoins_CanBeCollected: "Nhặt được xu từ rương",
  Terrain_StaysAhead: "Địa hình luôn có phía trước",
  Terrain_UsesEveryMiddleBlock: "Dùng đủ các khối địa hình",
  Score_FollowsFurthestDistance: "Điểm theo quãng đường xa nhất",
};
export const testName = (n: string) => TESTS[n] ?? n;

/** Việc harness làm trong một turn, viết để đứng sau chữ "Harness". */
const NOTES: Record<string, string> = {
  read_annotations: "ghi tên vật thể vào file Unity",
  saved_values: "kèm giá trị thật đang lưu trong prefab",
  edit_reindent: "chỉnh thụt lề cho khớp file",
  compile_check: "compile thử",
  ledger: "so test với trước khi sửa",
  background: "chạy test nền trong lúc model nghĩ",
  state_block: "nhắc project đang ở trạng thái nào",
  pretest: "chạy test trước khi giao bài",
  consistency: "so vật thể hỏng với các vật cùng loại",
};
export const noteName = (k: string) => NOTES[k] ?? k;
export const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Tên của một run: lời người dùng gõ, hoặc tên lỗi có sẵn. */
export const runTitle = (r: Pick<RunSummary, "ask" | "task">) => r.ask || taskTitle(r.task);

export function statusName(r: Pick<RunSummary, "status" | "exit" | "graded" | "job">) {
  if (r.job?.error && r.status !== "passed" && r.status !== "failed") return "Run bị lỗi";
  if (r.status === "passed") return "Thành công";
  if (r.status === "failed") return ({ max_time: "Hết giờ", max_turns: "Hết turn", stalled: "Model bị kẹt" } as Record<string, string>)[r.exit] ?? "Chưa sửa xong";
  if (r.status === "running") return "Đang chạy";
  if (r.status === "stopped") return "Dừng giữa chừng";
  return r.graded ? "Chưa chấm" : "Model đã dừng";
}

const MODELS: [RegExp, string][] = [[/nanbeige/i, "Nanbeige 3B"], [/lfm3/i, "LFM3 1.7B"], [/qwen3\.5-4b/i, "Qwen3.5 4B"], [/frognano/i, "FrogNano 4B"]];
/** "Nanbeige 3B + Dflash": tên model, và Dflash khi run dùng model nháp để viết nhanh hơn. */
export function modelName(r: Pick<RunSummary, "model" | "batch">) {
  const from = r.model || r.batch, name = MODELS.find(([re]) => re.test(from))?.[1] ?? from;
  return /-df(-|$)/.test(r.batch) ? `${name} + Dflash` : name;
}
/** Tên gọi của một nhóm run: cùng model, cùng ngày. */
export const runLabel = (r: Pick<RunSummary, "model" | "batch" | "date">) => `${modelName(r)}, ${Number(r.date.slice(8))}/${Number(r.date.slice(5, 7))}`;

/** Số turn và thời gian của cả run, kể cả các round mà log không giữ. */
export const allTurns = (r: Pick<RunSummary, "turns" | "rounds">) => r.rounds.turns ?? r.turns;
export const allTime = (r: Pick<RunSummary, "elapsed" | "rounds">) => r.rounds.elapsed ?? r.elapsed;

export type Feature = { name: string; why: string; flag: string; on: (h: HarnessInfo) => boolean; count?: string };
const flag = (f: string) => (h: HarnessInfo) => !!h.flags[f];
const part = (p: string) => (h: HarnessInfo) => !!h.flags.v8 && !h.off.includes(p);
export const FEATURES: { title: string; items: Feature[] }[] = [
  {
    title: "Trước khi model bắt đầu",
    items: [
      { name: "Chạy test trước khi giao bài", why: "Model biết ngay test nào đang fail.", flag: "pretest", on: flag("pretest"), count: "pretest" },
      { name: "So vật thể hỏng với các vật cùng loại", why: "Ví dụ: 12 cái gai khác có giá trị 0, riêng cái này là 1.", flag: "consistency", on: flag("consistency"), count: "consistency" },
      { name: "Chỉ ra dòng code đã chạy khi test fail", why: "Model bớt phải đoán đoạn nào liên quan.", flag: "line_runs", on: flag("line_runs") },
      { name: "Nhắc các số đặc biệt", why: "Nêu chỗ code hiểu số -1 hoặc 0 theo nghĩa riêng.", flag: "special_values", on: flag("special_values") },
    ],
  },
  {
    title: "Khi model đọc và sửa file",
    items: [
      { name: "Ghi tên vật thể vào file Unity", why: "File gốc chỉ có mã số, model không biết đó là cái gai hay đồng xu.", flag: "read_annotations", on: flag("read_annotations"), count: "read_annotations" },
      { name: "Kèm giá trị thật đang lưu trong prefab", why: "Game dùng giá trị trong prefab, không dùng số mặc định trong code.", flag: "saved_values", on: part("saved_values"), count: "saved_values" },
      { name: "Chỉnh thụt lề cho khớp file", why: "Model chép sai vài dấu cách thì lệnh sửa vẫn chạy.", flag: "edit_reindent", on: flag("edit_reindent"), count: "edit_reindent" },
      { name: "Compile thử sau mỗi lần sửa code", why: "Có lỗi thì model biết ngay, không đợi tới lúc chạy test.", flag: "compile", on: part("compile"), count: "compile_check" },
      { name: "Đưa sẵn cách sửa", why: "Đã tắt: model phải tự tìm ra cách sửa.", flag: "finding_fixes", on: flag("finding_fixes") },
      { name: "Đưa component mẫu để chép", why: "Đã tắt: mẫu chứa sẵn đáp án.", flag: "peer_component_template", on: flag("peer_component_template") },
    ],
  },
  {
    title: "Khi model chạy test",
    items: [
      { name: "So test với trước khi sửa", why: "Model biết lần sửa vừa rồi có tác dụng không.", flag: "v8", on: flag("v8"), count: "ledger" },
      { name: "Chạy test nền trong lúc model nghĩ", why: "Model nhận kết quả mà không phải chờ.", flag: "background", on: part("background"), count: "background" },
      { name: "Nhắc project đang ở trạng thái nào", why: "Đã đổi gì, test ra sao, file nào model cần đọc lại.", flag: "state_block", on: part("state_block"), count: "state_block" },
      { name: "Tự gỡ thay đổi vô ích", why: "Đã tắt: mọi thay đổi đều ở lại trong file.", flag: "revert", on: part("revert") },
      { name: "Dừng ngay khi pass hết", why: "Đã tắt: model tự quyết định lúc nào dừng.", flag: "green_stop", on: part("green_stop") },
    ],
  },
];

export const num = (n: number) => n.toLocaleString("vi-VN");
export function time(s: number) {
  const n = Math.round(s);
  if (n < 60) return `${n} giây`;
  return `${Math.floor(n / 60)} phút${n % 60 ? ` ${n % 60}` : ""}`;
}
export const base = (f: string) => f.split("/").pop() || f;
/** Lỗi đã quay video trong public/clips, kèm lời mô tả từng cảnh. */
export const CLIPS: Record<string, { before: string; after: string }> = {
  "mp-dev-02": { before: "Nhân vật chạm gai mà vẫn sống.", after: "Nhân vật chạm gai thì chết." },
};
