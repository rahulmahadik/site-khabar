// Runs before the page is drawn, so a dark page never flashes light.
document.documentElement.dataset.theme = localStorage.getItem("theme") || "light";
