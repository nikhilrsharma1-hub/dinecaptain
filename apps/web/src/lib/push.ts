/** Staff notifications on this device (Web Push). The service worker is /sw.js. */
import { api } from "@/app/api";

export type PushState = "unsupported" | "needs-install" | "off" | "on" | "blocked" | "server-off";

const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent);
const standalone = () => window.matchMedia("(display-mode: standalone)").matches || (navigator as unknown as { standalone?: boolean }).standalone === true;

export async function pushState(): Promise<PushState> {
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    return isIos() && !standalone() ? "needs-install" : "unsupported";
  }
  const cfg = await api<{ enabled: boolean }>("/push/config").catch(() => ({ enabled: false }));
  if (!cfg.enabled) return "server-off";
  if (Notification.permission === "denied") return "blocked";
  const reg = await navigator.serviceWorker.getRegistration("/");
  const sub = await reg?.pushManager.getSubscription();
  return sub && Notification.permission === "granted" ? "on" : "off";
}

function key(b64: string): Uint8Array {
  const raw = atob(b64.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (b64.length % 4)) % 4));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export async function enablePush(): Promise<PushState> {
  const cfg = await api<{ enabled: boolean; public_key: string | null }>("/push/config");
  if (!cfg.enabled || !cfg.public_key) return "server-off";
  const permission = await Notification.requestPermission();
  if (permission !== "granted") return permission === "denied" ? "blocked" : "off";
  const reg = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  await navigator.serviceWorker.ready;
  const sub = (await reg.pushManager.getSubscription())
    ?? (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key(cfg.public_key) as BufferSource }));
  const json = sub.toJSON();
  await api("/push/subscriptions", { body: { endpoint: json.endpoint, keys: json.keys, user_agent: navigator.userAgent.slice(0, 200) } });
  return "on";
}

export async function disablePush(): Promise<PushState> {
  const reg = await navigator.serviceWorker.getRegistration("/");
  const sub = await reg?.pushManager.getSubscription();
  if (sub) {
    await api("/push/unsubscribe", { body: { endpoint: sub.endpoint } }).catch(() => undefined);
    await sub.unsubscribe();
  }
  return "off";
}

export const PUSH_HELP: Record<PushState, string> = {
  unsupported: "This browser can't show notifications. Use Chrome on Android, or Safari on iPhone (iOS 16.4 or later).",
  "needs-install": "On iPhone, first add DineCaptain to your Home Screen (Share → Add to Home Screen), open it from there, then switch this on.",
  off: "Get a notification for tables assigned to you, even when the app is closed.",
  on: "You'll get a notification for tables assigned to you, even when the app is closed.",
  blocked: "Notifications are blocked for this site. Allow them in the browser's site settings, then try again.",
  "server-off": "Notifications aren't switched on for this installation yet.",
};
