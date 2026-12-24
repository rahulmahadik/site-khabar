// Copies the fonts the app needs and packs its icons into one file.
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";

const FONTS = {
  latin: "latin",
  devanagari: "devanagari",
  bangla: "bengali",
  odia: "oriya",
  gujarati: "gujarati",
  kannada: "kannada",
  tamil: "tamil",
  telugu: "telugu",
};

const ICONS = `calendar-check camera check chevron-left chevron-right clipboard-list clock download
  ellipsis file-text hard-hat history house inbox log-out mic moon package pencil phone phone-off plus
  shield-check siren sun sunrise triangle-alert users volume-2 wallet x`.split(/\s+/);

mkdirSync("app/static/fonts", { recursive: true });
let faces = "";
for (const [family, script] of Object.entries(FONTS)) {
  const folder = `node_modules/@fontsource-variable/anek-${family}`;
  const file = `anek-${family}-${script}-wght-normal.woff2`;
  copyFileSync(`${folder}/files/${file}`, `app/static/fonts/${file}`);
  const css = readFileSync(`${folder}/index.css`, "utf8");
  const [range] = css.slice(css.indexOf(file)).match(/unicode-range: [^;]+/);
  faces += `@font-face {
  font-family: "Anek";
  font-display: swap;
  font-weight: 100 800;
  src: url("fonts/${file}") format("woff2");
  ${range};
}\n`;
}
writeFileSync("styles/fonts.css", faces);
copyFileSync("node_modules/@fontsource-variable/anek-latin/LICENSE", "app/static/fonts/LICENSE");

const symbols = ICONS.map((name) => {
  const svg = readFileSync(`node_modules/lucide-static/icons/${name}.svg`, "utf8");
  const shapes = svg.slice(svg.indexOf(">", svg.indexOf("<svg")) + 1, svg.indexOf("</svg>"));
  return `<symbol id="${name}" viewBox="0 0 24 24">${shapes.replace(/\s+/g, " ").trim()}</symbol>`;
});
const licence = readFileSync("node_modules/lucide-static/LICENSE", "utf8").replace(/-{2,}/g, "").trim();
writeFileSync(
  "app/static/icons.svg",
  `<!--\nIcons from Lucide\n${licence}\n-->\n<svg xmlns="http://www.w3.org/2000/svg">\n${symbols.join("\n")}\n</svg>\n`,
);
