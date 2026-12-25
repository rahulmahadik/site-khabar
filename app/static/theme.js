// Runs before the page is drawn, so a dark page never flashes light and the menu never jumps.
document.documentElement.dataset.theme = localStorage.getItem("theme") || "light";
document.documentElement.dataset.side = localStorage.getItem("side") || (innerWidth < 1024 ? "closed" : "open");
