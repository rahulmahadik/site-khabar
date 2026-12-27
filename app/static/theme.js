// Runs before the page is drawn, so a dark page never flashes light and the menu never jumps.
document.documentElement.dataset.theme = localStorage.getItem("theme") || "light";
document.documentElement.dataset.side = localStorage.getItem("side") || (innerWidth < 1024 ? "closed" : "open");
// The walkthrough of the demo is only offered. It opens when somebody asks for it, and then goes on from page to page.
document.documentElement.dataset.tour = localStorage.getItem("tour") || "closed";
