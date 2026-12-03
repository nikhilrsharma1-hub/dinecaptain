import { create } from "zustand";

interface Toast { id: number; text: string; tone: "ok" | "crit" }
export const useToasts = create<{ items: Toast[]; push: (text: string, tone?: Toast["tone"]) => void; drop: (id: number) => void }>((set) => ({
  items: [],
  push: (text, tone = "ok") => {
    const id = Date.now() + Math.random();
    set((s) => ({ items: [...s.items, { id, text, tone }] }));
    setTimeout(() => set((s) => ({ items: s.items.filter((t) => t.id !== id) })), 3600);
  },
  drop: (id) => set((s) => ({ items: s.items.filter((t) => t.id !== id) })),
}));
export const toast = (text: string, tone?: "ok" | "crit") => useToasts.getState().push(text, tone);
