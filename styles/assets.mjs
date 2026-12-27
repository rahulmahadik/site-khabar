// Copies the fonts the app needs and packs its icons into one file.
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";

// Each file is used only for its own script, so a page loads only what it shows.
const FONTS = [
  ["latin", "latin", null],
  ["latin", "latin-ext", "U+20B9"],
  ["devanagari", "devanagari", "U+0900-097F"],
  ["bangla", "bengali", "U+0980-09FF"],
  ["gujarati", "gujarati", "U+0A80-0AFF"],
  ["odia", "oriya", "U+0B00-0B7F"],
  ["tamil", "tamil", "U+0B80-0BFF"],
  ["telugu", "telugu", "U+0C00-0C7F"],
  ["kannada", "kannada", "U+0C80-0CFF"],
  ["gurmukhi", "gurmukhi", "U+0A00-0A7F"],
  ["malayalam", "malayalam", "U+0D00-0D7F"],
];

const ICONS = `calendar-check camera check chevron-left chevron-right clipboard-list clock download
  ellipsis file-text handshake hard-hat history house inbox log-out megaphone mic moon package truck panel-left-close panel-left-open pencil phone phone-off plus printer search settings building-2 languages circle-question-mark message-circle-question-mark
  square loader-circle volume-2   shield-check siren sun sunrise triangle-alert users wallet x`.split(/\s+/);

mkdirSync("app/static/fonts", { recursive: true });
let faces = "";
for (const [family, script, only] of FONTS) {
  const folder = `node_modules/@fontsource-variable/anek-${family}`;
  const file = `anek-${family}-${script}-wght-normal.woff2`;
  copyFileSync(`${folder}/files/${file}`, `app/static/fonts/${file}`);
  const css = readFileSync(`${folder}/index.css`, "utf8");
  const range = only ?? css.slice(css.indexOf(file)).match(/unicode-range: ([^;]+)/)[1];
  faces += `@font-face {
  font-family: "Anek";
  font-display: ${family === "latin" ? "optional" : "swap"};
  font-weight: 100 800;
  src: url("fonts/${file}") format("woff2");
  unicode-range: ${range};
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
