// Định dạng dữ liệu giữa scripts/ui/server.py và app. Hai phía phải khớp nhau.

/** passed/failed: đã chấm. ungraded: chạy xong nhưng log không có điểm. running: log còn đang ghi. stopped: dừng giữa chừng. */
export type RunStatus = "passed" | "failed" | "ungraded" | "running" | "stopped";

/** p test qua trên t test, f là tên các test trượt. Báo cáo dài có thể thiếu tên, khi đó f ngắn hơn t - p. */
export type TestResult = { p: number; t: number; f: string[] };

export type RunSummary = {
  /** "<batch>/<game>/<task>/<seed>", dùng trong /api/runs/<key> */
  key: string;
  batch: string;
  /** Tên thư mục game, ví dụ "redrunner" */
  game: string;
  task: string;
  /** Tên model trong config.json cạnh log, rỗng khi không có */
  model: string;
  /** YYYY-MM-DD */
  date: string;
  status: RunStatus;
  exit: string;
  turns: number;
  /** elapsed_sec của log, tính cả Unity */
  elapsed: number;
  first: TestResult | null;
  last: TestResult | null;
  /** Một run có thể gồm nhiều round (chat mới). Log chỉ giữ round cuối; turns, elapsed ở đây là tổng mọi round. */
  rounds: { of: number; turns: number | null; elapsed: number | null };
  /** Giây Unix, lúc tệp log đổi lần cuối */
  mtime: number;
  /** Lời người dùng gõ khi giao việc trong app; rỗng khi chọn lỗi có sẵn hoặc chạy từ terminal */
  ask: string;
  /** key của run trước, khi run này là một lần nhắn tiếp */
  after: string;
  /** false: lỗi tự gõ, không có test để chấm */
  graded: boolean;
  /** Chỉ có ở run bắt đầu từ app. setup: đang mở Unity; model: model đang làm; grade: model đã dừng, đang chấm */
  job: { alive: boolean; stopping: boolean; stage: "setup" | "model" | "grade"; error: string } | null;
};

/** Chữ model đang viết. turn là turn đang viết; think và say chỉ giữ phần cuối, chars là tổng độ dài. */
export type Live = { turn: number; think: string; say: string; tool: string; chars: number };

/** Máy này chạy được run mới không. problem rỗng là chạy được. */
export type Ready = { models: string[]; problem: string; busy: string | null };

export type Task = {
  id: string;
  /** Thư mục trong tasks/, ví dụ "multi-place-dev" */
  set: string;
  /** Mô tả lỗi gốc, tiếng Anh */
  report: string;
  /** Số chỗ hỏng, từ fault_locations trong expected.json */
  faults: number;
};

export type Index = { runs: RunSummary[]; tasks: Task[] };

export type ToolCall = {
  tool: string;
  file: string;
  query: string;
  out: string;
  /** null khi chưa có kết quả */
  ok: boolean | null;
  /** Chỉ có ở Edit */
  edit?: { old: string; new: string; add: number; del: number };
  /** Chỉ có ở run_tests, null khi test không chạy được */
  test?: TestResult | null;
};

/** Một việc harness đã làm trong lượt. */
export type Note = { kind: string; text: string };

export type Turn = {
  n: number;
  /** Giây model chạy, null khi log không ghi */
  sec: number | null;
  /** Token ngữ cảnh của lượt, null khi log không ghi */
  ctx: number | null;
  think: string;
  say: string;
  calls: ToolCall[];
  notes: Note[];
  /** Kết quả test mới nhất nhận trong lượt */
  test: TestResult | null;
};

export type RunDetail = RunSummary & {
  system: string;
  report: string;
  /** Phần đầu tin nhắn gửi cho model, trước kết quả test */
  prompt: string;
  /** Harness kể lại các round trước, rỗng ở round đầu */
  record: string;
  pretest: string;
  /** Rỗng khi harness không tìm ra điểm khác */
  peers: string;
  /** Tên mọi test model thấy, theo thứ tự trong mã nguồn; rỗng khi không tìm ra */
  names: string[];
  /** Test ẩn, null khi log không có */
  hidden: { p: number; t: number } | null;
  steps: Turn[];
  /** Log còn giữ các file đã sửa, nên nhắn tiếp được */
  kept: boolean;
};

export type HarnessInfo = {
  file: string;
  limits: { steps: number; seconds: number; context: number; output: number };
  /** Cờ đúng/sai trong mục unity của cấu hình */
  flags: Record<string, boolean>;
  /** Các phần của v8 bị tắt (v8_off) */
  off: string[];
  /** Số lần mỗi kind xuất hiện trong mọi lượt chạy đã đọc */
  counts: Record<string, number>;
};
