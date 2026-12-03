import { create } from "zustand";
import { api, ApiError, type Me } from "./api";

interface SessionState {
  me: Me | null;
  status: "loading" | "ready";
  /** Where to go once signed in (set by login/sign-up/invite forms; guest-only pages redirect there). */
  next: string | null;
  load: () => Promise<Me | null>;
  set: (me: Me | null, next?: string) => void;
  logout: () => Promise<void>;
}

export const useSession = create<SessionState>((set) => ({
  me: null,
  status: "loading",
  next: null,
  load: async () => {
    try {
      const me = await api<Me>("/auth/me");
      set({ me, status: "ready" });
      return me;
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 401) console.warn(e);
      set({ me: null, status: "ready" });
      return null;
    }
  },
  set: (me, next) => set({ me, status: "ready", next: next ?? null }),
  logout: async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    set({ me: null, status: "ready", next: null });
  },
}));

/** Where a signed-in person should land. */
export const homeFor = (me: Me) => {
  if (!me.active) return me.workspaces.length ? "/choose" : "/signup";
  // People who work the floor or the kitchen land on the screen they use all shift.
  if (me.active.role === "chef") return "/kds";
  if (me.active.role === "cashier") return "/app/billing";
  return ["waiter", "captain", "cleaner"].includes(me.active.role) ? "/staff" : "/app";
};
