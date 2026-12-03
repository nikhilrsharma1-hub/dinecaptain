import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { BookOpen, Globe, Link2Off, RefreshCw } from "lucide-react";
import { Badge, Button, Logo, Spinner } from "@/ui";
import { api, ApiError, type DnsSteps, type LiveMenu } from "../api";
import { CheckList, ProviderSteps } from "../components/DnsGuide";
import { Monogram } from "../components/Monogram";
import { MenuTab, Notice, useBrand } from "../live/GuestApp";
import { toast } from "../toast";

/** The restaurant's door / counter / social-media code: its menu, to browse. Ordering needs a table's code. */
export function MenuPage() {
  const [data, setData] = useState<{ restaurant: { name: string; primary_color: string }; menu: LiveMenu } | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const load = () => {
    setError(null);
    api<typeof data>(`/public/menu?host=${encodeURIComponent(window.location.host)}`).then(setData).catch((e) => setError(e instanceof ApiError ? e : new ApiError(0, "offline", "Can't connect right now.")));
  };
  useEffect(load, []);
  useBrand(data?.restaurant.primary_color);
  useEffect(() => { if (data) document.title = `${data.restaurant.name} · Menu`; }, [data]);

  if (error?.status === 404) return <Notice icon={<Globe size={30} aria-hidden />} title="No restaurant here" body="Check the address, or scan the restaurant's code again." />;
  if (error?.code === "menu_not_published") return <Notice icon={<BookOpen size={30} aria-hidden />} title="The menu is on its way" body="This restaurant hasn't published its menu yet." />;
  if (error) return <Notice icon={<RefreshCw size={30} aria-hidden />} title="Can't load the menu" body={error.message} action={<Button size="lg" onClick={load}>Try again</Button>} />;
  if (!data) return <div className="grid min-h-dvh place-items-center text-brand" role="status" aria-label="Loading"><Spinner size={28} /></div>;
  return (
    <div className="min-h-dvh bg-surface-3">
      <div className="mx-auto min-h-dvh w-full max-w-[520px] bg-surface pb-10 shadow-card">
        <header className="flex items-center gap-3 px-5 pb-3 pt-4">
          <Monogram name={data.restaurant.name} color={data.restaurant.primary_color} size={42} className="rounded-full" />
          <p className="truncate font-display text-lg font-bold leading-tight">{data.restaurant.name}</p>
        </header>
        <MenuTab menu={data.menu} error={null} cart={[]} setCart={() => undefined} retry={load} browseOnly />
      </div>
    </div>
  );
}

/** DNS steps an owner shared with whoever manages their domain. No account: just the records and a check button. */
export function DnsStepsPage() {
  const { token = "" } = useParams();
  const [data, setData] = useState<DnsSteps | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [checking, setChecking] = useState(false);
  useEffect(() => {
    api<DnsSteps>(`/public/dns-steps/${encodeURIComponent(token)}`).then(setData).catch((e) => setError(e instanceof ApiError ? e : null));
  }, [token]);
  useEffect(() => { document.title = data ? `Connect ${data.hostname}` : "Connect a domain"; }, [data]);

  if (error) return <Notice icon={<Link2Off size={30} aria-hidden />} title="This link isn't valid any more" body={error.status === 404 ? "Ask the restaurant to send a new one from their DineCaptain settings." : error.message} />;
  if (!data) return <div className="grid min-h-dvh place-items-center text-brand" role="status" aria-label="Loading"><Spinner size={28} /></div>;
  const check = async () => {
    setChecking(true);
    try {
      const next = await api<DnsSteps>(`/public/dns-steps/${encodeURIComponent(token)}/check`, { method: "POST" });
      setData(next);
      if (next.status === "active") toast(`${next.hostname} is connected`);
    } catch (e) { toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit"); }
    setChecking(false);
  };
  return (
    <main className="min-h-dvh bg-surface-3 px-4 py-8">
      <div className="mx-auto grid max-w-2xl gap-5">
        <Logo size={28} />
        <section className="rounded-xl border bg-surface p-5 md:p-6">
          <p className="text-sm text-ink-2">{data.restaurant} asked you to connect</p>
          <h1 className="mt-1 break-all font-mono text-xl font-bold">{data.hostname}</h1>
          <p className="mt-2 text-sm text-ink-2">
            to their DineCaptain ordering app. Add the {data.records.length || 2} DNS records below for <span className="font-mono">{data.zone}</span>.
            Nothing else on the domain changes{data.mode === "apex" ? ", except that the bare domain will open DineCaptain instead of any site there now" : ""}.
          </p>
          <div className="mt-4">{data.status === "active" ? <Badge tone="ok" className="!text-ink">Connected. Thank you!</Badge> : <Badge tone="warn" className="!text-ink">Waiting for DNS</Badge>}</div>
        </section>
        {data.status === "pending" && (
          <>
            <section className="rounded-xl border bg-surface p-5 md:p-6">
              <h2 className="text-md font-bold">Records to add</h2>
              <div className="mt-3"><ProviderSteps records={data.records} mode={data.mode} /></div>
            </section>
            <section className="rounded-xl border bg-surface p-5 md:p-6">
              <h2 className="text-md font-bold">Check your work</h2>
              <div className="mt-3"><CheckList check={data.check} detail={data.check_detail} mode={data.mode} /></div>
              <Button className="mt-4" disabled={checking} icon={checking ? <Spinner size={16} /> : <RefreshCw size={15} aria-hidden />} onClick={() => void check()}>Check DNS now</Button>
              <p className="mt-2 text-xs text-ink-2">HTTPS is switched on automatically once both records are right.</p>
            </section>
          </>
        )}
      </div>
    </main>
  );
}
