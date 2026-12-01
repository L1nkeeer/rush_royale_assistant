export interface DeadCodeTheme {
  id: string;
  name: string;
  mode: "dark" | "light";
  accent: string;
  surface: string;
  tint: number;
}

export const DEADCODE_THEMES: DeadCodeTheme[] = [
  { id: "unreachable", name: "Unreachable", mode: "dark", accent: "#8FE8CC", surface: "#050808", tint: 24 },
  { id: "midnight", name: "Midnight", mode: "dark", accent: "#1DE6B4", surface: "#060A0B", tint: 20 },
  { id: "vector", name: "Vector", mode: "dark", accent: "#72B8AA", surface: "#070B0A", tint: 22 },
  { id: "graphite", name: "Graphite", mode: "dark", accent: "#C8D6D0", surface: "#0A0B0B", tint: 14 },
  { id: "aurora", name: "Aurora", mode: "dark", accent: "#A96EFF", surface: "#09070D", tint: 24 },
  { id: "sunset", name: "Sunset", mode: "dark", accent: "#FF8A4C", surface: "#0C0806", tint: 22 },
  { id: "bloodline", name: "Bloodline", mode: "dark", accent: "#FF4D5E", surface: "#0C0607", tint: 22 },
  { id: "pine", name: "Pine", mode: "dark", accent: "#4BD98B", surface: "#060B08", tint: 24 },
  { id: "ice", name: "Ice", mode: "dark", accent: "#5AA9FF", surface: "#06090E", tint: 22 },
  { id: "paper", name: "Paper", mode: "light", accent: "#1F9C99", surface: "#EFF3F2", tint: 12 },
  { id: "custom", name: "Custom", mode: "dark", accent: "#8FE8CC", surface: "#050808", tint: 24 },
];

export const DEADCODE_ACCENT_SWATCHES = [
  "#1DE6B4",
  "#4BD98B",
  "#8FE8CC",
  "#5AA9FF",
  "#818CF8",
  "#A96EFF",
  "#F472B6",
  "#FF4D5E",
  "#FF8A4C",
  "#FBBF24",
  "#D6DBD9",
  "#8C9693",
];

export const DEADCODE_SURFACE_SWATCHES: { color: string; mode: "dark" | "light" }[] = [
  { color: "#050808", mode: "dark" },
  { color: "#070B0A", mode: "dark" },
  { color: "#090B0E", mode: "dark" },
  { color: "#0B090D", mode: "dark" },
  { color: "#0C0808", mode: "dark" },
  { color: "#080B09", mode: "dark" },
  { color: "#0C0D0E", mode: "dark" },
  { color: "#121417", mode: "dark" },
  { color: "#ECEFED", mode: "light" },
  { color: "#F3F1EC", mode: "light" },
  { color: "#ECF1F6", mode: "light" },
  { color: "#F6F7F7", mode: "light" },
];
