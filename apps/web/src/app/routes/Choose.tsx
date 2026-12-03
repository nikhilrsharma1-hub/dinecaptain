import { useNavigate } from "react-router";
import { ChevronRight, LogOut } from "lucide-react";
import { Button } from "@/ui";
import { api, ROLE_LABEL, type Me } from "../api";
import { AuthLayout } from "../components/AuthLayout";
import { homeFor, useSession } from "../session";
import { Monogram } from "../components/Monogram";

export function Choose() {
  const nav = useNavigate();
  const { me, set, logout } = useSession();
  if (!me) return null;
  const pick = async (tenant_id: string) => {
    const next = await api<Me>("/auth/switch", { body: { tenant_id } });
    set(next);
    nav(homeFor(next), { replace: true });
  };
  return (
    <AuthLayout title="Choose a restaurant" sub={`Signed in as ${me.user.email}`}>
      {me.workspaces.length === 0 ? (
        <p className="text-md text-ink-2">You're not part of any restaurant yet. Ask your manager to invite you, or create your own.</p>
      ) : (
        <ul className="grid gap-3">
          {me.workspaces.map((w) => (
            <li key={w.tenant_id}>
              <button onClick={() => pick(w.tenant_id)}
                className="flex w-full items-center gap-4 rounded-xl border bg-surface p-4 text-left transition hover:border-brand hover:shadow-card">
                <Monogram name={w.tenant_name} size={44} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-md font-bold">{w.tenant_name}</span>
                  <span className="block text-sm text-ink-3">{ROLE_LABEL[w.role]}</span>
                </span>
                <ChevronRight size={18} className="text-ink-3" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-6 flex flex-wrap gap-3">
        <Button variant="ghost" icon={<LogOut size={16} />} onClick={async () => { await logout(); nav("/login"); }}>Sign out</Button>
      </div>
    </AuthLayout>
  );
}
