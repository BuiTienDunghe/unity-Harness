import { useApi } from "../api";
import type { HarnessInfo } from "../types";
import { FEATURES, num, time } from "../words";
import { Fold } from "./Parts";

const TOOLS: [string, string, string, boolean][] = [
  ["Read, Edit", "Đọc và sửa file.", "có sẵn từ agent gốc", false],
  ["Search, run_tests", "Tìm trong project và chạy test Unity.", "harness thêm", true],
  ["Write, Glob, Bash", "Agent gốc có ba tool này, model trong harness v8 thì không.", "harness bỏ", true],
];

export function Harness() {
  const { data: h, error } = useApi<HarnessInfo>("/api/harness");
  if (!h) return <div className="stage">{error && <p className="alert" role="alert">{error}</p>}</div>;
  const known = new Set(FEATURES.flatMap((g) => g.items.map((i) => i.flag)));
  return (
    <div className="stage">
      <div className="page">
        <h1>Harness giúp model những gì</h1>
        <p className="mid">Vạch xanh ở lề là việc harness đang làm thêm cho model. Con số là số lần việc đó đã xảy ra trong các run app đọc được.</p>
        {FEATURES.map((g) => (
          <section key={g.title}>
            <h3>{g.title}</h3>
            {g.items.map((i) => {
              const on = i.on(h), c = i.count ? h.counts[i.count] ?? 0 : null;
              return <div key={i.flag} className={on ? "prop ov" : "prop off"}><div><p>{i.name}</p><small>{i.why}{on && c === 0 && " Chưa xảy ra trong run nào."}</small></div><code>{i.flag}</code><span className="val">{!on ? "Tắt" : !c ? "Bật" : `${num(c)} lần`}</span></div>;
            })}
          </section>
        ))}
        <section>
          <h3>Tool model được dùng</h3>
          {TOOLS.map(([t, why, w, ov]) => <div key={t} className={ov ? "prop ov" : "prop"}><div><p className="mono">{t}</p><small>{why}</small></div><span className="val">{w}</span></div>)}
        </section>
        <section>
          <h3>Giới hạn mỗi run</h3>
          {[["Số turn mỗi round", num(h.limits.steps)], ["Thời gian cho model", time(h.limits.seconds)], ["Context", `${num(h.limits.context)} token`], ["Model viết mỗi turn", `${num(h.limits.output)} token`]].map(([k, v]) => <div key={k} className="prop"><p>{k}</p><span className="val">{v}</span></div>)}
        </section>
        <Fold className="line" label="Các cờ khác trong cấu hình" aside={<code>{h.file}</code>}><pre>{Object.entries(h.flags).filter(([k]) => !known.has(k)).map(([k, v]) => `${k}: ${v}`).join("\n")}</pre></Fold>
      </div>
    </div>
  );
}
