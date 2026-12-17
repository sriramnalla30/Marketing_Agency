/* Campaign Desk: the small builders every screen uses. Every value is added as a text node, never parsed as markup. */
"use strict";
var Desk = {};
(function (D) {
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  D.el = function (tag, attrs) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      var value = attrs[key];
      if (value === null || value === undefined || value === false) return;
      if (key === "class") node.className = value;
      else if (key.indexOf("on") === 0) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    });
    for (var i = 2; i < arguments.length; i++) D.append(node, arguments[i]);
    return node;
  };
  D.append = function (node, kid) {
    if (kid === null || kid === undefined || kid === false) return;
    if (Array.isArray(kid)) kid.forEach(function (k) { D.append(node, k); });
    else node.appendChild(kid.nodeType ? kid : document.createTextNode(String(kid)));
  };
  var el = D.el;

  D.isNumber = function (v) { return typeof v === "number" && isFinite(v); };
  D.money = function (v, places) {
    if (!D.isNumber(v)) return "n/a";
    var p = places === undefined ? (Math.abs(v - Math.round(v)) < 0.005 ? 0 : 2) : places;
    var text = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: p, maximumFractionDigits: p });
    return (v < 0 ? "-$" : "$") + text;
  };
  D.cents = function (v) { return D.isNumber(v) ? D.money(v / 100) : "n/a"; };
  D.count = function (v) { return D.isNumber(v) ? v.toLocaleString("en-US", { maximumFractionDigits: 4 }) : "n/a"; };
  D.percent = function (v) { return D.isNumber(v) ? D.count(v) + "%" : "n/a"; };
  D.day = function (iso, withYear) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
    if (!m) return iso || "n/a";
    return MONTHS[Number(m[2]) - 1] + " " + Number(m[3]) + (withYear ? ", " + m[1] : "");
  };
  D.plural = function (n, word) { return D.count(n) + " " + word + (n === 1 ? "" : "s"); };
  D.share = function (part, whole) { return whole > 0 ? Math.max(0, Math.min(100, 100 * part / whole)) : 0; };
  D.words = function (name) { return String(name || "").replace(/_/g, " "); };
  D.sentence = function (text) { return text ? text.charAt(0).toUpperCase() + text.slice(1) : ""; };
  D.chip = function (text, kind) { return el("span", { "class": "chip " + kind }, text); };

  /* The data block of this page, or null when the page has none. */
  D.block = function (id) {
    var node = document.getElementById(id);
    return node ? JSON.parse(node.textContent) : null;
  };

  D.newId = function () {
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return Array.prototype.map.call(bytes, function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
  };

  /* Kept for this tab only; a browser that refuses storage simply forgets on reload. */
  D.recall = function (key) {
    try { return window.sessionStorage.getItem(key); } catch (e) { return null; }
  };
  D.keep = function (key, value) {
    try {
      if (value === null) window.sessionStorage.removeItem(key);
      else window.sessionStorage.setItem(key, value);
    } catch (e) { /* the choice then lasts until reload */ }
  };

  var speaking = null;
  D.announce = function (text) {
    var region = document.getElementById("announce");
    if (!region) return;
    clearTimeout(speaking);
    region.textContent = "";
    speaking = setTimeout(function () { region.textContent = text; }, 30);
  };

  /* Puts plain text on the clipboard; resolves to false when the browser will not. */
  D.copy = function (text) {
    function byHand() {
      var holder = el("pre", { "class": "sr-only" }, text);
      document.body.appendChild(holder);
      var range = document.createRange(), selection = window.getSelection(), done = false;
      range.selectNodeContents(holder);
      selection.removeAllRanges();
      selection.addRange(range);
      try { done = document.execCommand("copy"); } catch (e) { done = false; }
      selection.removeAllRanges();
      holder.remove();
      return done;
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, byHand);
    }
    return Promise.resolve(byHand());
  };

  var toggle = document.getElementById("theme");
  function theme(name) {
    document.documentElement.setAttribute("data-theme", name);
    toggle.textContent = name === "dark" ? "Light" : "Dark";
    toggle.setAttribute("aria-label", "Switch to " + (name === "dark" ? "light" : "dark") + " colours");
  }
  var saved = null;
  try { saved = localStorage.getItem("desk-theme"); } catch (e) { saved = null; }
  var system = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function followSystem() { theme(saved || (system && system.matches ? "dark" : "light")); }
  followSystem();
  /* The computer's setting keeps being followed until a choice is made here. */
  if (system && system.addEventListener) system.addEventListener("change", followSystem);
  toggle.addEventListener("click", function () {
    var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    saved = next;
    theme(next);
    try { localStorage.setItem("desk-theme", next); } catch (e) { /* the choice then lasts for this visit */ }
  });
  document.getElementById("skip").addEventListener("click", function (event) {
    event.preventDefault();  // the hash is the route, so the link must not change it
    document.getElementById("app").focus();
  });
})(Desk);
