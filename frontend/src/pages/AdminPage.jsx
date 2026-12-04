import { useCallback, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { Page, PageTitle } from "../components/ui";
import { api } from "../lib/api";
import DepartmentsTab from "../components/admin/DepartmentsTab";
import UsersTab from "../components/admin/UsersTab";
import RolesTab from "../components/admin/RolesTab";
import OrganizationTab from "../components/admin/OrganizationTab";
import { ErrorText } from "../components/admin/shared";

const TABS = [
  ["users", "Users & API keys"],
  ["departments", "Departments"],
  ["roles", "Roles"],
  ["organization", "Organization"],
];

export default function AdminPage() {
  const [tab, setTab] = useState("users");
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");

  const reload = useCallback(async () => {
    const [departments, users, roles] = await Promise.all([
      api.admin.departments(), api.admin.users(), api.admin.roles(),
    ]);
    setData({ departments, users, roles });
  }, []);

  useEffect(() => {
    reload().catch((e) => setErr(e.message));
  }, [reload]);

  return (
    <Page>
      <PageTitle title="Admin" sub="Manage departments, users and access." />
      <div className="mb-5 flex flex-wrap gap-1 border-b border-line">
        {TABS.map(([id, label]) => (
          <button key={id} onClick={() => setTab(id)}
            className={`-mb-px border-b-2 px-4 py-2.5 text-[14.5px] font-medium transition ${
              tab === id ? "border-ink text-ink" : "border-transparent text-muted hover:text-ink"
            }`}>
            {label}
          </button>
        ))}
      </div>

      {err && <ErrorText>{err}</ErrorText>}
      {!data && !err && <Loader2 className="animate-spin text-muted" />}
      {data && tab === "users" && <UsersTab {...data} reload={reload} />}
      {data && tab === "departments" && <DepartmentsTab departments={data.departments} reload={reload} />}
      {data && tab === "roles" && <RolesTab roles={data.roles} />}
      {tab === "organization" && <OrganizationTab />}
    </Page>
  );
}