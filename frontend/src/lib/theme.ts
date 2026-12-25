/** Dark/light theme with localStorage + system preference on first visit. */

export type Theme = "dark" | "light";

const KEY = "vebox.theme";

export function initialTheme(): Theme {
  const stored = localStorage.getItem(KEY);
  if (stored === "dark" || stored === "light") return stored;
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem(KEY, theme);
}

export function toggleTheme(theme: Theme): Theme {
  const next: Theme = theme === "dark" ? "light" : "dark";
  applyTheme(next);
  return next;
}
