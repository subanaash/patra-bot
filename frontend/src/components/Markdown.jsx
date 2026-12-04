import { Fragment, createContext, useContext } from "react";
import DataTable from "./DataTable";

const CiteCtx = createContext(null);

// Plain text: turns [n] into a clickable chip when source n exists (otherwise leaves it as typed)
function Plain({ text }) {
  const cite = useContext(CiteCtx);
  if (!cite) return text;
  return text.split(/(\[\d{1,2}\])/g).map((part, i) => {
    const m = part.match(/^\[(\d{1,2})\]$/);
    const src = m && cite.sources.find((s) => s.n === Number(m[1]));
    if (!src) return part;
    return (
      <button
        key={i}
        type="button"
        onClick={() => cite.onCite(src)}
        title={`${src.filename}${src.page ? ` · p. ${src.page}` : ""}`}
        className="mx-0.5 inline-grid h-[18px] min-w-[18px] -translate-y-0.5 place-items-center rounded-full border border-line bg-surface2 px-1 align-middle text-[11px] font-medium leading-none text-muted transition duration-150 hover:border-ink/30 hover:text-ink"
      >
        {src.n}
      </button>
    );
  });
}

// Tiny dependency-free renderer for the subset of markdown chat answers use:
// headings, bullet / numbered lists, fenced code, **bold**, *italic*, `inline code`.
// Everything is rendered as React nodes (never innerHTML), so model output can't inject markup.

function inline(text, keyPrefix) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/g).filter(Boolean);
  return parts.map((p, i) => {
    const k = `${keyPrefix}-${i}`;
    if (p.startsWith("**") && p.endsWith("**") && p.length > 4) return <strong key={k} className="font-semibold">{p.slice(2, -2)}</strong>;
    if (p.startsWith("`") && p.endsWith("`") && p.length > 2)
      return <code key={k} className="rounded bg-surface2 px-1.5 py-0.5 font-mono text-[0.88em]">{p.slice(1, -1)}</code>;
    if (p.startsWith("*") && p.endsWith("*") && p.length > 2) return <em key={k}>{p.slice(1, -1)}</em>;
    return <Plain key={k} text={p} />;
  });
}

const splitRow = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
const isSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l || "");

export default function Markdown({ text = "", sources, onCite }) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const out = [];
  let i = 0;
  let key = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (line.trim().startsWith("```")) {
      const buf = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith("```")) buf.push(lines[i++]);
      i++;
      out.push(
        <pre key={key++} className="my-3 overflow-x-auto rounded-xl border border-line bg-surface2 p-3.5 text-[13px] leading-relaxed">
          <code className="font-mono">{buf.join("\n")}</code>
        </pre>
      );
      continue;
    }

    if (line.includes("|") && isSep(lines[i + 1])) {
      const columns = splitRow(line);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        const r = splitRow(lines[i++]);
        while (r.length < columns.length) r.push("");
        rows.push(r.slice(0, columns.length).map((c) => c.replace(/\*\*/g, "").replace(/<br\s*\/?>/gi, "\n")));
      }
      out.push(<DataTable key={key++} columns={columns.map((c) => c.replace(/\*\*/g, ""))} rows={rows} />);
      continue;
    }

    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) {
      const size = ["text-[19px]", "text-[17px]", "text-[16px]", "text-[15px]"][h[1].length - 1];
      out.push(<h3 key={key++} className={`mb-1 mt-4 font-semibold first:mt-0 ${size}`}>{inline(h[2], `h${key}`)}</h3>);
      i++;
      continue;
    }

    if (/^\s*[-*•]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items = [];
      while (i < lines.length && (ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*•]\s+/).test(lines[i])) {
        items.push(lines[i].replace(ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*•]\s+/, ""));
        i++;
      }
      const Tag = ordered ? "ol" : "ul";
      out.push(
        <Tag key={key++} className={`my-2 space-y-1 pl-5 ${ordered ? "list-decimal" : "list-disc"} marker:text-muted`}>
          {items.map((it, n) => <li key={n} className="pl-1">{inline(it, `li${key}-${n}`)}</li>)}
        </Tag>
      );
      continue;
    }

    if (!line.trim()) { i++; continue; }

    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|\s*[-*•]\s|\s*\d+[.)]\s)/.test(lines[i]) && !(lines[i].includes("|") && isSep(lines[i + 1]))) para.push(lines[i++]);
    out.push(
      <p key={key++} className="my-2 first:mt-0 last:mb-0">
        {para.map((l, n) => <Fragment key={n}>{n > 0 && <br />}{inline(l, `p${key}-${n}`)}</Fragment>)}
      </p>
    );
  }

  const cite = onCite && sources?.some((s) => s?.n) ? { sources, onCite } : null;
  return (
    <CiteCtx.Provider value={cite}>
      <div className="text-[15px] leading-7">{out}</div>
    </CiteCtx.Provider>
  );
}