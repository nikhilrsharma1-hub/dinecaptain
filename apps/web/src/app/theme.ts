import { useEffect } from "react";
import { create } from "zustand";

type Theme = "light" | "dark";
const initial = (): Theme => {
  try {
    const saved = localStorage.getItem("dc-theme");
    if (saved === "light" || saved === "dark") return saved;
    return matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  } catch {
    return "light";
  }
};

export const useThemeStore = create<{ theme: Theme; toggle: () => void }>((set, get) => ({
  theme: initial(),
  toggle: () => {
    const theme = get().theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("dc-theme", theme); } catch { /* storage unavailable */ }
    set({ theme });
  },
}));

export function useTheme() {
  return useThemeStore();
}

export function useApplyTheme() {
  const theme = useThemeStore((s) => s.theme);
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
}
