import { create } from "zustand";
import { Button } from "@/ui";
import { Dialog } from "./Dialog";

interface Ask { title: string; body: string; cta: string; danger?: boolean; resolve: (ok: boolean) => void }
const useConfirm = create<{ ask: Ask | null }>(() => ({ ask: null }));

/** Promise-based confirmation in our own dialog (never the browser's). */
export const confirmAsk = (a: Omit<Ask, "resolve">) => new Promise<boolean>((resolve) => useConfirm.setState({ ask: { ...a, resolve } }));

export function ConfirmHost() {
  const ask = useConfirm((s) => s.ask);
  const done = (ok: boolean) => { ask?.resolve(ok); useConfirm.setState({ ask: null }); };
  return (
    <Dialog open={!!ask} onClose={() => done(false)} title={ask?.title ?? ""}
      footer={<><Button variant="secondary" onClick={() => done(false)}>Cancel</Button><Button data-autofocus variant={ask?.danger ? "danger" : "primary"} onClick={() => done(true)}>{ask?.cta}</Button></>}>
      <p className="text-md text-ink-2">{ask?.body}</p>
    </Dialog>
  );
}
