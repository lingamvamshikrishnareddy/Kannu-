import { useColorScheme } from "react-native";
import type { Severity } from "../../shared/types";

const light = {
  ground: "#e8eeea", paper: "#fbfdfb", sunk: "#dde6e0", ink: "#14231e", soft: "#51645c", line: "#c5d2ca",
  green: "#0f3a30", greenInk: "#e9f2ec", act: "#17594a", actInk: "#ffffff", marigold: "#f2a900",
  marigoldWash: "#fdf0cb", red: "#b8321c", redWash: "#f9e1db", ok: "#2f9e6e",
};
const dark: typeof light = {
  ground: "#10201b", paper: "#182c26", sunk: "#0c1915", ink: "#e6efe9", soft: "#9db3a8", line: "#2f473e",
  green: "#0a1a15", greenInk: "#e9f2ec", act: "#7fcab2", actInk: "#0b1f19", marigold: "#f2a900",
  marigoldWash: "#43360f", red: "#f08a74", redWash: "#45201a", ok: "#4cc08e",
};
export type Colours = typeof light;
export const useColours = (): Colours => (useColorScheme() === "dark" ? dark : light);
export const font = {
  body: "AnekLatin_400Regular", medium: "AnekLatin_500Medium", bold: "AnekLatin_600SemiBold", head: "AnekLatin_700Bold",
};
export const severityColours = (c: Colours, s: Severity) =>
  s === "high" ? [c.redWash, c.red] : s === "medium" ? [c.marigoldWash, c.ink] : [c.sunk, c.ink];
