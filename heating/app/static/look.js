"use strict";
// Which look this browser has chosen. Runs before the page is drawn, so nothing flashes.
const LOOK = (() => { try { return localStorage.getItem("look") === "classic" ? "classic" : "glass"; } catch { return "glass"; } })();
document.getElementById("glass").disabled = LOOK === "classic";
