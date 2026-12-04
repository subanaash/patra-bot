import { useEffect, useRef, useState } from "react";
import { Check, Copy, Download, FileSpreadsheet, FileText, Table2 } from "lucide-react";
import { downloadCSV, downloadExcel, printReport } from "../lib/export";

/** Structured table (a document comparison or data results) with report download. */
export default function DataTable({ columns, rows, title }) {
  // Only a document comparison is a "Comparison report" (its first column is "aspect").
  // Any other table, such as an answer from a spreadsheet, is simply "Results".
  const heading = title || (columns[0] === "aspect" ? "Comparison report" : "Results");

  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const [note, setNote] = useState("");
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return;
    const away = (e) => { if (!ref.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);

  // A single value (one row AND one column) is just a sentence, so no box or table.
  // This must stay after the hooks above, because hooks can't come after an early return.
  if (rows.length === 0 || (rows.length === 1 && columns.length === 1)) return null;

  const copy = async () => {
    const tsv = [columns, ...rows].map((r) => r.join("\t")).join("\n");
    try { await navigator.clipboard.writeText(tsv); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch {}
  };

  const isNum = (v) => v !== "" && v != null && /^[-+$€£₹]?\s?[\d,]+(\.\d+)?\s?%?$/.test(String(v).trim());
  const numCol = columns.map((_, j) => rows.length > 0 && rows.every((r) => isNum(r[j])));

  // Neutral grey palette, derived from the theme text colour so it works in light and dark mode
  const grey = {
    "--grid": "color-mix(in srgb, var(--text) 12%, transparent)",
    "--head": "color-mix(in srgb, var(--text) 6%, var(--surface))",
    "--hover": "color-mix(in srgb, var(--text) 6%, var(--surface))",
    "--border": "color-mix(in srgb, var(--text) 12%, transparent)",
    "--surface-2": "color-mix(in srgb, var(--text) 6%, var(--surface))",
  };

  const item = "flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-[13.5px] hover:bg-surface2";

  return (
    <div style={grey} className="my-4 overflow-hidden rounded-2xl border border-line bg-surface shadow-[var(--shadow)]">
      <div className="flex items-center gap-2 border-b border-line px-3.5 py-2.5">
        <Table2 size={15} className="text-muted" />
        <span className="flex-1 truncate text-[13.5px] font-medium">{heading}</span>
        <span className="hidden text-[12px] text-muted sm:inline">{rows.length} row{rows.length === 1 ? "" : "s"}</span>
        <button onClick={copy}
          className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-[12.5px] text-muted transition hover:bg-surface2 hover:text-ink">
          {copied ? <Check size={14} /> : <Copy size={14} />} {copied ? "Copied" : "Copy"}
        </button>
        <div ref={ref} className="relative">
          <button onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand px-2.5 py-1 text-[12.5px] font-medium text-on-brand transition hover:opacity-85">
            <Download size={14} /> Download
          </button>
          {open && (
            <div role="menu" className="absolute right-0 z-20 mt-1.5 w-52 rounded-xl border border-line bg-surface p-1.5 shadow-[var(--shadow-pop)]">
              <button role="menuitem" className={item} onClick={() => { downloadExcel(heading, columns, rows); setOpen(false); }}>
                <FileSpreadsheet size={15} /> Excel (.xls)
              </button>
              <button role="menuitem" className={item} onClick={() => { downloadCSV(heading, columns, rows); setOpen(false); }}>
                <FileText size={15} /> CSV (.csv)
              </button>
              <button role="menuitem" className={item}
                onClick={() => { setNote(printReport(heading, columns, rows) ? "" : "Allow pop-ups to export a PDF."); setOpen(false); }}>
                <FileText size={15} /> PDF report
              </button>
            </div>
          )}
        </div>
      </div>
      <div className="max-h-[480px] overflow-auto">
        <table className="w-full min-w-[480px] border-collapse text-left text-[13.5px]">
          <thead className="sticky top-0 z-10 bg-[var(--head)]">
            <tr>
              {columns.map((c, i) => (
                <th key={i}
                  className={`whitespace-nowrap border-b-2 border-[var(--grid)] px-4 py-3 text-[11.5px] font-semibold uppercase tracking-wider text-muted ${i > 0 ? "border-l" : ""} ${numCol[i] ? "text-right" : ""}`}>
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i} className="border-b border-[var(--grid)] transition-colors last:border-b-0 hover:bg-[var(--hover)]">
                {row.map((cell, j) => (
                  <td key={j}
                    className={`px-4 py-3 align-top leading-6 ${j > 0 ? "border-l border-[var(--grid)]" : ""} ${j === 0 ? "font-medium" : ""} ${numCol[j] ? "text-right tabular-nums" : ""}`}>
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {note && <p className="border-t border-line px-3.5 py-2 text-[12px] text-danger">{note}</p>}
    </div>
  );
}