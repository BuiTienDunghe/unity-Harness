import { useEffect, useRef, useState } from "react";
import type { Live } from "../types";
import { Prose } from "./Parts";

/** Server gửi chữ theo từng đợt nửa giây; cho hiện dần để mắt theo kịp. `total` là độ dài thật, vì `text` chỉ giữ phần cuối. */
function useTyped(text: string, total: number) {
  const [shown, setShown] = useState(total), at = useRef(total);
  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches || total < at.current) { at.current = total; setShown(total); return; }
    let frame = 0, then = performance.now();
    // Tính theo thời gian, không theo số khung hình, để máy đang bận chạy model vẫn hiện kịp chữ
    const step = (now: number) => {
      const left = total - at.current;
      if (left <= 0) return;
      at.current = Math.min(total, at.current + Math.max(1, left * (1 - Math.exp(-(now - then) / 180))));
      then = now;
      setShown(at.current);
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [total]);
  return text.slice(0, Math.max(0, text.length - Math.max(0, Math.round(total - shown))));
}

/** Turn đang viết dở: suy nghĩ mờ dần ở trên, lời của model ở dưới. */
export function LiveTurn({ live }: { live: Live }) {
  const think = useTyped(live.think, Math.max(live.think.length, live.chars - live.say.length)), say = useTyped(live.say, live.say.length);
  return (
    <section className="turn live-turn" aria-label={`Turn ${live.turn}, đang viết`}>
      {think && <div className="thinking tall"><p>{think}</p></div>}
      {say && <div className="say"><Prose text={say} /></div>}
    </section>
  );
}
