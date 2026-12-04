import { lazy, Suspense, useEffect, type ReactNode } from "react";
import { createBrowserRouter, Navigate, Outlet, RouterProvider, useLocation, useRouteError } from "react-router";
import { Button, Logo, Spinner } from "@/ui";
import { AppLayout } from "./components/AppLayout";
import { Billing } from "./live/Billing";
import { CameraAreas } from "./live/CameraAreas";
import { Cameras } from "./live/Cameras";
import { Inventory } from "./live/Inventory";
import { GuestApp } from "./live/GuestApp";
import { Kitchen } from "./live/Kitchen";
import { LiveFloor } from "./live/LiveFloor";
import { Operator } from "./live/Operator";
import { Receipt } from "./live/Receipt";
import { Reports } from "./live/Reports";
import { SandboxPay } from "./live/SandboxPay";
import { WaiterApp } from "./live/WaiterApp";
import { ConfirmHost } from "./components/Confirm";
import { Toasts } from "./components/Toasts";
import { Choose } from "./routes/Choose";
import { CustomersPage, TakeawayQueuePage } from "./routes/Growth";
import { Reception } from "./routes/Reception";
import { AdminPage } from "./routes/Admin";
import { ReservePage } from "./routes/Reserve";
import { Incidents } from "./routes/Incidents";
import { PrivacyPage, TermsPage } from "./routes/Legal";
import { CameraWall } from "./live/CameraWall";
import { OffersPage } from "./routes/Offers";
import { GrowthHubPage } from "./routes/GrowthHub";
import { DnsStepsPage, MenuPage } from "./routes/PublicPages";
import { RewardsPage } from "./routes/Rewards";
import { PickupStatusPage, TakeawayOrderPage } from "./routes/Takeaway";
import { QrKitPage, QrPrintPage } from "./routes/QrKit";
import { Floor } from "./routes/Floor";
import { Join } from "./routes/Join";
import { Login } from "./routes/Login";
import { Menu } from "./routes/Menu";
import { Overview } from "./routes/Overview";
import { ForgotPassword, ResetPassword } from "./routes/Recover";
import { Settings } from "./routes/Settings";
import { SetupBilling, SetupBrand, SetupGoLive, SetupIndex, SetupOperator, SetupProfile } from "./routes/Setup";
import { Signup } from "./routes/Signup";
import { Staff } from "./routes/Staff";
import { api } from "./api";
import { homeFor, useSession } from "./session";
import { useApplyTheme } from "./theme";

const Prototype = lazy(() => import("@/proto/Shell").then((m) => ({ default: m.Shell })));

function Splash() {
  return (
    <div className="grid min-h-dvh place-items-center" role="status" aria-label="Loading">
      <div className="flex flex-col items-center gap-5"><Logo size={36} /><Spinner className="text-brand" /></div>
    </div>
  );
}

function Root() {
  useApplyTheme();
  const { status, load } = useSession();
  useEffect(() => { void load(); }, [load]);
  useCanonicalHost();
  return (
    <>
      {status === "loading" ? <Splash /> : <Outlet />}
      <ConfirmHost />
      <Toasts />
    </>
  );
}

/** A renamed restaurant address keeps working: send visitors (and old printed QR codes) on to the current one. */
function useCanonicalHost() {
  useEffect(() => {
    const host = window.location.hostname;
    let known: string | null = null;
    try { known = sessionStorage.getItem(`dc-canonical-${host}`); } catch { /* private mode */ }
    if (known === "") return;
    void api<{ canonical: string | null }>(`/public/host?host=${encodeURIComponent(host)}`).then(({ canonical }) => {
      try { sessionStorage.setItem(`dc-canonical-${host}`, canonical ?? ""); } catch { /* private mode */ }
      if (canonical && canonical !== host) {
        const { protocol, port, pathname, search, hash } = window.location;
        window.location.replace(`${protocol}//${canonical}${port ? `:${port}` : ""}${pathname}${search}${hash}`);
      }
    }).catch(() => undefined);
  }, []);
}

const LEADS = ["owner", "manager", "captain"];
const ROLES = { floor: [...LEADS, "waiter", "cleaner", "cashier"], kitchen: [...LEADS, "chef"], leads: LEADS, desk: [...LEADS, "cashier"], stock: ["owner", "manager", "chef"], takeaway: [...LEADS, "waiter", "cashier", "chef"], reception: [...LEADS, "waiter", "cashier"], incidents: [...LEADS, "waiter", "cashier", "cleaner", "chef"] };

function RequireWorkspace({ managers, only, children }: { managers?: boolean; only?: keyof typeof ROLES; children?: ReactNode }) {
  const me = useSession((s) => s.me);
  const loc = useLocation();
  if (!me) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />;
  if (!me.active) return <Navigate to="/choose" replace />;
  if (managers && !["owner", "manager"].includes(me.active.role)) return <Navigate to="/app" replace />;
  if (only && !ROLES[only].includes(me.active.role)) return <Navigate to={homeFor(me)} replace />;
  return children ?? <Outlet />;
}

function RequireUser() {
  const me = useSession((s) => s.me);
  return me ? <Outlet /> : <Navigate to="/login" replace />;
}

function GuestOnly() {
  const { me, next } = useSession();
  return me ? <Navigate to={next ?? homeFor(me)} replace /> : <Outlet />;
}

function Home() {
  const me = useSession((s) => s.me);
  return <Navigate to={me ? homeFor(me) : "/login"} replace />;
}

function ErrorPage({ notFound }: { notFound?: boolean }) {
  const err = useRouteError() as { status?: number } | undefined;
  const missing = notFound || err?.status === 404;
  return (
    <div className="grid min-h-dvh place-items-center p-6 text-center">
      <div className="max-w-sm">
        <Logo size={32} className="mb-8" />
        <h1 className="text-2xl font-extrabold tracking-tight">{missing ? "This page doesn't exist" : "Something went wrong"}</h1>
        <p className="mt-2 text-ink-2">{missing ? "Check the address, or head back to your restaurant." : "Reload the page. If it keeps happening, let us know."}</p>
        <a href="/" className="mt-6 inline-block"><Button size="lg">Go to DineCaptain</Button></a>
      </div>
    </div>
  );
}

const router = createBrowserRouter([
  {
    element: <Root />,
    errorElement: <ErrorPage />,
    children: [
      { index: true, element: <Home /> },
      { element: <GuestOnly />, children: [
        { path: "login", element: <Login /> },
        { path: "signup", element: <Signup /> },
        { path: "forgot-password", element: <ForgotPassword /> },
      ] },
      { path: "reset-password", element: <ResetPassword /> },
      { path: "join", element: <Join /> },
      { element: <RequireUser />, children: [{ path: "choose", element: <Choose /> }, { path: "admin", element: <AdminPage /> }] },
      {
        path: "app",
        element: <RequireWorkspace><AppLayout /></RequireWorkspace>,
        children: [
          { index: true, element: <Overview /> },
          { path: "settings", element: <Settings /> },
          { element: <RequireWorkspace managers />, children: [
            { path: "setup", element: <SetupIndex /> },
            { path: "setup/profile", element: <SetupProfile /> },
            { path: "setup/brand", element: <SetupBrand /> },
            { path: "setup/billing", element: <SetupBilling /> },
            { path: "setup/eoperator", element: <SetupOperator /> },
            { path: "setup/golive", element: <SetupGoLive /> },
            { path: "staff", element: <Staff /> },
            { path: "floor", element: <Floor /> },
            { path: "qr", element: <QrKitPage /> },
            { path: "customers", element: <CustomersPage /> },
            { path: "offers", element: <OffersPage /> },
            { path: "growth", element: <GrowthHubPage /> },
            { path: "reports", element: <Reports /> },
          ] },
          { path: "menu", element: <Menu /> },
          { path: "live", element: <RequireWorkspace only="leads"><LiveFloor /></RequireWorkspace> },
          { path: "cameras", element: <RequireWorkspace only="leads"><Cameras /></RequireWorkspace> },
          { path: "cameras/wall", element: <RequireWorkspace only="leads"><CameraWall /></RequireWorkspace> },
          { path: "cameras/:cameraId", element: <RequireWorkspace only="leads"><CameraAreas /></RequireWorkspace> },
          { path: "operator", element: <RequireWorkspace only="leads"><Operator /></RequireWorkspace> },
          { path: "billing", element: <RequireWorkspace only="desk"><Billing /></RequireWorkspace> },
          { path: "inventory", element: <RequireWorkspace only="stock"><Inventory /></RequireWorkspace> },
          { path: "takeaway", element: <RequireWorkspace only="takeaway"><TakeawayQueuePage /></RequireWorkspace> },
          { path: "reception", element: <RequireWorkspace only="reception"><Reception /></RequireWorkspace> },
          { path: "incidents", element: <RequireWorkspace only="incidents"><Incidents /></RequireWorkspace> },
        ],
      },
      { path: "staff", element: <RequireWorkspace only="floor"><WaiterApp /></RequireWorkspace> },
      { path: "kds", element: <RequireWorkspace only="kitchen"><Kitchen /></RequireWorkspace> },
      { path: "app/qr/print", element: <RequireWorkspace managers><QrPrintPage /></RequireWorkspace> },
      { path: "menu", element: <MenuPage /> },
      { path: "reserve", element: <ReservePage /> },
      { path: "terms", element: <TermsPage /> },
      { path: "privacy", element: <PrivacyPage /> },
      { path: "order", element: <TakeawayOrderPage /> },
      { path: "pickup/:token", element: <PickupStatusPage /> },
      { path: "rewards", element: <RewardsPage /> },
      { path: "dns-steps/:token", element: <DnsStepsPage /> },
      { path: "receipt/:billId", element: <RequireWorkspace only="floor"><Receipt /></RequireWorkspace> },
      { path: "t/:token", element: <GuestApp /> },
      { path: "pay/sandbox/:ref", element: <SandboxPay /> },
      { path: "prototype", element: <Suspense fallback={<Splash />}><Prototype /></Suspense> },
      { path: "*", element: <ErrorPage notFound /> },
    ],
  },
]);

export function App() {
  return <RouterProvider router={router} />;
}
