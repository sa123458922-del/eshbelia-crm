/**
 * Light / dark / system theme, kept per browser in localStorage. The `dark` class on <html>
 * switches the CSS variables in globals.css (tailwind `darkMode: ["class"]`).
 */

export const THEMES = ["light", "dark", "system"] as const;
export type Theme = (typeof THEMES)[number];

export const THEME_KEY = "eshbelia.theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

export function storedTheme(): Theme {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return THEMES.includes(value as Theme) ? (value as Theme) : "system";
  } catch {
    return "system"; // storage blocked (private mode, policies)
  }
}

export function resolvedDark(theme: Theme): boolean {
  return (
    theme === "dark" ||
    (theme === "system" && window.matchMedia(DARK_QUERY).matches)
  );
}

export function applyTheme(theme: Theme): void {
  const dark = resolvedDark(theme);
  const root = document.documentElement;
  root.classList.toggle("dark", dark);
  root.style.colorScheme = dark ? "dark" : "light";
}

export function saveTheme(theme: Theme): void {
  try {
    if (theme === "system") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, theme);
  } catch {
    // not remembered, still applied for this page
  }
  applyTheme(theme);
}

/** Follow the device while the choice is "system"; returns the unsubscribe. */
export function watchSystemTheme(onChange: () => void): () => void {
  const media = window.matchMedia(DARK_QUERY);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

/**
 * Runs in <head> before the first paint, so a dark page never flashes white. Kept tiny and
 * self-contained: it can't import anything.
 */
export const THEME_BOOT_SCRIPT = `(function(){try{var t=localStorage.getItem(${JSON.stringify(
  THEME_KEY,
)});var d=t==="dark"||(t!=="light"&&window.matchMedia(${JSON.stringify(
  DARK_QUERY,
)}).matches);var r=document.documentElement;if(d)r.classList.add("dark");r.style.colorScheme=d?"dark":"light";}catch(e){}})();`;
