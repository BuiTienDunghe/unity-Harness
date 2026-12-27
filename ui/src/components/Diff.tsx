import { MultiFileDiff } from "@pierre/diffs/react";
import { memo, useMemo } from "react";
import type { ToolCall } from "../types";
import { base } from "../words";

const YAML = /\.(prefab|unity|asset|anim|controller|mat|meta)$/;
const OPTIONS = {
  theme: "dark-plus", themeType: "dark", diffStyle: "unified", diffIndicators: "classic", hunkSeparators: "simple",
  disableFileHeader: true, disableLineNumbers: true, overflow: "wrap", parseDiffOptions: { context: 1 }, lineDiffType: "word",
  // Dòng dài tự xuống hàng, nên không cần thanh cuộn ngang
  unsafeCSS: "[data-code] { scrollbar-gutter: auto; scrollbar-width: none; overflow: hidden; }",
} as const;

/** Model chép cả khối kèm thụt lề; bỏ phần thụt chung cho dễ đọc. */
function trim(a: string, b: string): [string, string] {
  const lines = (s: string) => s.replace(/\t/g, "    ").split("\n");
  const both = [...lines(a), ...lines(b)].filter((l) => l.trim());
  const cut = both.length ? Math.min(...both.map((l) => l.length - l.trimStart().length)) : 0;
  const join = (s: string) => { const t = lines(s).map((l) => l.slice(cut)).join("\n"); return t.endsWith("\n") ? t : t + "\n"; };
  return [join(a), join(b)];
}

export default memo(function Diff({ call }: { call: ToolCall }) {
  const { old: a, new: b } = call.edit!;
  const files = useMemo(() => {
    const [x, y] = trim(a, b), name = base(call.file), lang = YAML.test(name) ? ("yaml" as const) : undefined;
    return [{ name, contents: x, lang }, { name, contents: y, lang }];
  }, [a, b, call.file]);
  return <MultiFileDiff className="diff" oldFile={files[0]} newFile={files[1]} options={OPTIONS} />;
});
