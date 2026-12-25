// Lets the phone put the console on its home screen, and show a clear page when there is no internet.
const { worker } = document.currentScript.dataset;
if ("serviceWorker" in navigator) navigator.serviceWorker.register(worker, { scope: "/" }).catch(() => {});

const noInternet = document.getElementById("offline");
if (noInternet) {
  window.addEventListener("offline", () => (noInternet.hidden = false));
  window.addEventListener("online", () => (noInternet.hidden = true));
}
