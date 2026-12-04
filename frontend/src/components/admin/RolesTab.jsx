import { Check } from "lucide-react";
import { card } from "../ui";

const LABELS = {
  read: "Read documents and chat",
  upload: "Upload documents",
  extract: "Extract records and reports",
  delete_own: "Delete own documents",
  delete_any: "Delete any document in the department",
};
const ORDER = Object.keys(LABELS);

export default function RolesTab({ roles }) {
  const names = Object.keys(roles);
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted">
        What each role can do. Admins also see every department; all other roles only see their own department.
      </p>
      <div className={`${card} overflow-x-auto`}>
        <table className="w-full min-w-[560px] text-left text-[14px]">
          <thead className="border-b border-line text-[12px] uppercase tracking-wider text-muted">
            <tr>
              <th className="px-5 py-3">Permission</th>
              {names.map((r) => <th key={r} className="px-3 py-3 text-center">{r}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {ORDER.map((p) => (
              <tr key={p}>
                <td className="px-5 py-3">{LABELS[p]}</td>
                {names.map((r) => (
                  <td key={r} className="px-3 py-3 text-center">
                    {roles[r].includes(p) ? <Check size={16} className="mx-auto text-accent" /> : <span className="text-muted">—</span>}
                  </td>
                ))}
              </tr>
            ))}
            <tr>
              <td className="px-5 py-3">Manage departments, users and API keys</td>
              {names.map((r) => (
                <td key={r} className="px-3 py-3 text-center">
                  {r === "admin" ? <Check size={16} className="mx-auto text-accent" /> : <span className="text-muted">—</span>}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}