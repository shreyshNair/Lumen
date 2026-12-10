// Fails (exit 1) if any text/background pair in the theme is below WCAG AA contrast (4.5:1 for body text).
// Reads the colours straight from src/app/globals.css so the check follows the theme.
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../src/app/globals.css", import.meta.url), "utf8");
const color = (name) => {
  const m = css.match(new RegExp(`--${name}:[ \t]*(#[0-9a-fA-F]{6})`));
  if (!m) throw new Error(`--${name} not found in globals.css`);
  return m[1];
};
const lum = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

// [text, background] pairs actually used in the UI.
const PAIRS = [
  ["ink", "bg"], ["ink", "panel"], ["muted", "bg"], ["muted", "panel"], ["accent", "bg"], ["accent", "panel"],
  ["up", "bg"], ["up", "panel"], ["down", "bg"], ["down", "panel"], ["bg", "accent"],
];
let failed = 0;
for (const [fg, bg] of PAIRS) {
  const r = ratio(color(fg), color(bg));
  const ok = r >= 4.5;
  if (!ok) failed++;
  console.log(`${ok ? "ok  " : "FAIL"} ${fg.padEnd(6)} on ${bg.padEnd(6)} ${r.toFixed(2)}:1`);
}
console.log(failed ? `${failed} pair(s) below WCAG AA 4.5:1` : "All colour pairs meet WCAG AA (4.5:1).");
process.exit(failed ? 1 : 0);
