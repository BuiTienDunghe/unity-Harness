import { ArrowUp, ChevronDown } from "lucide-react";
import type { ReactNode, Ref } from "react";
import type { Ready } from "../types";
import { modelName } from "../words";
import { Spinner } from "./ui/spinner";

type Props = {
  box?: Ref<HTMLTextAreaElement>; rows: number; text: string; label: string; placeholder: string; send: string; sending: boolean;
  ready: Ready | undefined; model: string; onModel: (m: string) => void; onText: (t: string) => void; onSend: () => void; children?: ReactNode;
};

/** Ô nhập ở trang mở đầu và ở cuối một run: lời nhắn, model và nút gửi. */
export function Composer({ box, rows, text, label, placeholder, send, sending, ready, model, onModel, onText, onSend, children }: Props) {
  return (
    <div className="composer">
      <textarea ref={box} rows={rows} value={text} aria-label={label} placeholder={placeholder} onChange={(e) => onText(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); if (!sending) onSend(); } }} />
      <div className="under">
        {!ready ? <span className="dim">Đang tìm model trên máy</span>
          : ready.problem ? <span className="dim">{ready.problem}</span>
          : ready.models.length > 1 ? <label className="pick"><select value={model} onChange={(e) => onModel(e.target.value)} aria-label="Chọn model">{ready.models.map((m) => <option key={m} value={m}>{modelName({ model: m, batch: "" })}</option>)}</select><ChevronDown size={13} /></label>
          : <span className="mid">{modelName({ model, batch: "" })} đang mở</span>}
        <span className="end">{children}<button className="send" onClick={onSend} disabled={sending} aria-label={send}>{sending ? <Spinner size={14} /> : <ArrowUp size={17} />}</button></span>
      </div>
    </div>
  );
}
