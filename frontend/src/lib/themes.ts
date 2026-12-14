// Add one entry per theme. Each id must have a matching
// `html[data-theme="<id>"]` block in src/styles/themes/.
export const THEMES = [
  { id: "warm-sunset", name: "暖阳日落" },
  { id: "forest-lime", name: "森野青柠" },
  { id: "cyber-violet", name: "赛博魅紫" },
] as const;

export type ThemeId = (typeof THEMES)[number]["id"];

export const DEFAULT_THEME: ThemeId = "warm-sunset";
export const THEME_STORAGE_KEY = "techatlas.theme";

export function isThemeId(value: string | null): value is ThemeId {
  return THEMES.some((theme) => theme.id === value);
}

export function themeName(id: ThemeId): string {
  return THEMES.find((theme) => theme.id === id)?.name ?? THEMES[0].name;
}

export function nextThemeId(current: ThemeId): ThemeId {
  const index = THEMES.findIndex((theme) => theme.id === current);
  return THEMES[(index + 1) % THEMES.length].id;
}
