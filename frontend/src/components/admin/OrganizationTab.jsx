import { useEffect, useState } from "react";
import { Check, Loader2 } from "lucide-react";
import { btnPrimary, card, inputCls } from "../ui";
import { api } from "../../lib/api";
import { ErrorText, Field } from "./shared";

export default function OrganizationTab() {
  const [org, setOrg] = useState(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    api.admin.organization().then(setOrg).catch((e) => setErr(e.message));
  }, []);

  if (!org) return err ? <ErrorText>{err}</ErrorText> : <Loader2 className="animate-spin text-muted" />;

  const set = (k) => (e) => { setSaved(false); setOrg({ ...org, [k]: e.target.value }); };
  const allSkills = org.available_skills;
  const enabled = org.skills ?? allSkills; // null on the server means "all skills"
  const toggle = (s) => {
    setSaved(false);
    const next = enabled.includes(s) ? enabled.filter((x) => x !== s) : [...enabled, s];
    setOrg({ ...org, skills: next.length === allSkills.length ? null : next });
  };

  const save = async () => {
    setBusy(true);
    setErr("");
    try {
      await api.admin.saveOrganization({
        name: org.name, description: org.description, rules: org.rules,
        skills: org.skills, record_templates: org.record_templates ?? {},
      });
      setSaved(true);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`${card} space-y-4 p-5`}>
      <Field label="Company name"><input className={inputCls} value={org.name} maxLength={200} onChange={set("name")} /></Field>
      <Field label="About the company (the assistant uses this as context)">
        <textarea className={inputCls} rows={3} maxLength={2000} value={org.description} onChange={set("description")} />
      </Field>
      <Field label="Rules for the assistant (tone, what to avoid, how to answer)">
        <textarea className={inputCls} rows={4} maxLength={3000} value={org.rules} onChange={set("rules")} />
      </Field>
      <div>
        <p className="mb-2 text-[13px] font-medium text-muted">Skills the assistant may use</p>
        <div className="flex flex-wrap gap-2">
          {allSkills.map((s) => (
            <label key={s} className="flex cursor-pointer items-center gap-2 rounded-xl border border-line px-3 py-2 text-[13.5px]">
              <input type="checkbox" checked={enabled.includes(s)} onChange={() => toggle(s)} /> {s}
            </label>
          ))}
        </div>
      </div>
      <ErrorText>{err}</ErrorText>
      <div className="flex items-center gap-3">
        <button className={btnPrimary} onClick={save} disabled={busy}>
          {busy && <Loader2 size={16} className="animate-spin" />} Save
        </button>
        {saved && <span className="flex items-center gap-1 text-sm text-ok"><Check size={15} /> Saved</span>}
      </div>
    </div>
  );
}