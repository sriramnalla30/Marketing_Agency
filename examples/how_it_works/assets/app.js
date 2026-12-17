(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var CONFIG = window.HOW_IT_WORKS || { diagrams: [] };
  var DIAGRAMS = CONFIG.diagrams || [];

  var canvas = document.getElementById("canvas");
  var viewport = document.getElementById("viewport");
  var tabsEl = document.getElementById("tabs");
  var simbar = document.getElementById("simbar");
  var simScenarios = document.getElementById("sim-scenarios");
  var simStatus = document.getElementById("sim-status");
  var btnPrev = document.getElementById("sim-prev");
  var btnPlay = document.getElementById("sim-play");
  var btnNext = document.getElementById("sim-next");
  var btnAll = document.getElementById("sim-all");
  var zoomLabel = document.getElementById("zoom-label");
  var btnFit = document.getElementById("btn-fit");
  var btnIn = document.getElementById("btn-in");
  var btnOut = document.getElementById("btn-out");
  var btnSvg = document.getElementById("btn-svg");
  var btnTheme = document.getElementById("btn-theme");

  var state = {
    tab: 0,
    scenarioIdx: 0,
    stepIdx: 0,
    fullPath: false,
    timer: null,
    scale: 1,
    tx: 0,
    ty: 0,
    dragging: false,
    sx: 0,
    sy: 0,
    stx: 0,
    sty: 0,
    dark: false
  };

  var NODE_VARS = {
    input: { bg: "--input-bg", bd: "--input-bd", ink: "--input-ink" },
    ai: { bg: "--ai-bg", bd: "--ai-bd", ink: "--ai-ink" },
    code: { bg: "--code-bg", bd: "--code-bd", ink: "--code-ink" },
    dec: { bg: "--dec-bg", bd: "--dec-bd", ink: "--dec-ink" },
    stop: { bg: "--stop-bg", bd: "--stop-bd", ink: "--stop-ink" },
    data: { bg: "--data-bg", bd: "--data-bd", ink: "--data-ink" }
  };

  var TONE_VAR = {
    main: "--edge-main",
    yes: "--edge-yes",
    branch: "--edge-branch",
    stop: "--edge-stop",
    data: "--edge-data",
    code: "--edge-yes"
  };

  var BAND_VARS = {
    input: { fill: "--band-1", bd: "--input-bd", ink: "--input-ink" },
    ai: { fill: "--band-2", bd: "--ai-bd", ink: "--ai-ink" },
    code: { fill: "--band-3", bd: "--code-bd", ink: "--code-ink" },
    data: { fill: "--band-4", bd: "--data-bd", ink: "--data-ink" }
  };

  function el(tag, attrs, text) {
    var node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (attrs[k] !== null && attrs[k] !== undefined) node.setAttribute(k, String(attrs[k]));
      });
    }
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function portPoint(node, port) {
    var hw = node.w / 2, hh = node.h / 2;
    if (port === "N") return [node.x, node.y - hh];
    if (port === "S") return [node.x, node.y + hh];
    if (port === "E") return [node.x + hw, node.y];
    if (port === "W") return [node.x - hw, node.y];
    return [node.x, node.y];
  }

  function autoPorts(a, b) {
    var dx = b.x - a.x, dy = b.y - a.y;
    if (Math.abs(dx) >= Math.abs(dy)) return dx >= 0 ? ["E", "W"] : ["W", "E"];
    return dy >= 0 ? ["S", "N"] : ["N", "S"];
  }

  function orthogonalPoints(start, end, fp, tp, via) {
    var pts = [start];
    if (via && via.length) {
      via.forEach(function (p) { pts.push(p); });
    } else {
      var sx = start[0], sy = start[1], ex = end[0], ey = end[1];
      if (Math.abs(sx - ex) > 1 && Math.abs(sy - ey) > 1) {
        var fH = fp === "E" || fp === "W", tH = tp === "E" || tp === "W";
        if (fH && !tH) pts.push([ex, sy]);
        else if (!fH && tH) pts.push([sx, ey]);
        else if (fH && tH) { var mx = (sx + ex) / 2; pts.push([mx, sy], [mx, ey]); }
        else { var my = (sy + ey) / 2; pts.push([sx, my], [ex, my]); }
      }
    }
    pts.push(end);
    var clean = [];
    pts.forEach(function (p) {
      if (!clean.length || Math.hypot(p[0] - clean[clean.length - 1][0], p[1] - clean[clean.length - 1][1]) > 0.5) {
        clean.push([Math.round(p[0] * 10) / 10, Math.round(p[1] * 10) / 10]);
      }
    });
    return clean;
  }

  function roundedPathD(pts, radius) {
    if (pts.length < 2) return "";
    var d = ["M", pts[0][0], pts[0][1]];
    for (var i = 1; i < pts.length - 1; i++) {
      var p0 = pts[i - 1], p1 = pts[i], p2 = pts[i + 1];
      var d1 = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]);
      var d2 = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
      var r = Math.min(radius, d1 / 2, d2 / 2);
      if (r < 1) { d.push("L", p1[0], p1[1]); continue; }
      var ax = p1[0] - ((p1[0] - p0[0]) / d1) * r, ay = p1[1] - ((p1[1] - p0[1]) / d1) * r;
      var bx = p1[0] + ((p2[0] - p1[0]) / d2) * r, by = p1[1] + ((p2[1] - p1[1]) / d2) * r;
      d.push("L", ax, ay, "Q", p1[0], p1[1], bx, by);
    }
    d.push("L", pts[pts.length - 1][0], pts[pts.length - 1][1]);
    return d.join(" ");
  }

  function bestLabelPoint(pts) {
    var bestLen = -1, bestMid = [(pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2];
    for (var i = 0; i < pts.length - 1; i++) {
      var len = Math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]);
      var bonus = Math.abs(pts[i + 1][1] - pts[i][1]) < 1 ? 1.25 : 1.0;
      if (len * bonus > bestLen) {
        bestLen = len * bonus;
        bestMid = [(pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2];
      }
    }
    return bestMid;
  }

  function buildDefs() {
    var defs = el("defs");
    Object.keys(TONE_VAR).forEach(function (tone) {
      var marker = el("marker", {
        id: "arr-" + tone, viewBox: "0 0 10 10", refX: "8.8", refY: "5",
        markerWidth: "7", markerHeight: "7", orient: "auto-start-reverse"
      });
      marker.appendChild(el("path", { d: "M 1.2 1.8 L 8.8 5 L 1.2 8.2 z", fill: cssVar(TONE_VAR[tone]) }));
      defs.appendChild(marker);
    });
    var activeMarker = el("marker", {
      id: "arr-active", viewBox: "0 0 10 10", refX: "8.8", refY: "5",
      markerWidth: "8", markerHeight: "8", orient: "auto-start-reverse"
    });
    activeMarker.appendChild(el("path", { d: "M 1.2 1.8 L 8.8 5 L 1.2 8.2 z", fill: cssVar("--glow") }));
    defs.appendChild(activeMarker);

    var shadow = el("filter", { id: "shadow", x: "-8%", y: "-10%", width: "116%", height: "126%" });
    shadow.appendChild(el("feDropShadow", {
      dx: "0", dy: "2", stdDeviation: "3",
      "flood-color": state.dark ? "#000000" : "#0f172a",
      "flood-opacity": state.dark ? "0.42" : "0.08"
    }));
    defs.appendChild(shadow);

    var glow = el("filter", { id: "active-glow", x: "-16%", y: "-20%", width: "132%", height: "140%" });
    glow.appendChild(el("feDropShadow", {
      dx: "0", dy: "0", stdDeviation: "6",
      "flood-color": cssVar("--glow"), "flood-opacity": "0.55"
    }));
    defs.appendChild(glow);
    return defs;
  }

  function activeMask(diagram) {
    if (!diagram.hasSimulator || !diagram.scenarios || !diagram.scenarios.length) return null;
    var sc = diagram.scenarios[state.scenarioIdx] || diagram.scenarios[0];
    var steps = sc.steps || [];
    var upto = state.fullPath ? steps.length - 1 : Math.min(state.stepIdx, steps.length - 1);
    var visitedNodes = {};
    var visitedEdges = {};
    for (var i = 0; i <= upto; i++) {
      visitedNodes[steps[i].node] = true;
      if (steps[i].edge) visitedEdges[steps[i].edge] = true;
    }
    var cur = steps[upto];
    return {
      scenario: sc,
      stepNum: upto + 1,
      total: steps.length,
      currentNode: cur ? cur.node : null,
      currentEdge: cur ? cur.edge : null,
      message: cur ? cur.msg : "",
      visitedNodes: visitedNodes,
      visitedEdges: visitedEdges
    };
  }

  function renderBand(band, width) {
    var v = BAND_VARS[band.tone] || BAND_VARS.code;
    var g = el("g");
    g.appendChild(el("rect", {
      x: 20, y: band.y, width: width - 40, height: band.h, rx: 14,
      fill: cssVar(v.fill), stroke: cssVar(v.bd), "stroke-opacity": "0.26",
      "stroke-width": "1.2", "stroke-dasharray": "6 5"
    }));
    g.appendChild(el("text", {
      x: 38, y: band.y + 22, fill: cssVar(v.ink),
      "font-size": "11.5", "font-weight": "700", "letter-spacing": "0.07em",
      "font-family": "system-ui, -apple-system, sans-serif"
    }, band.label));
    return g;
  }

  function textBlock(g, cx, cy, title, sub, inkVar, compact) {
    var tY = sub ? cy - (compact ? 4 : 6) : cy + 4;
    g.appendChild(el("text", {
      x: cx, y: tY, fill: cssVar(inkVar), "text-anchor": "middle",
      "font-size": compact ? "11.8" : "13", "font-weight": "700",
      "font-family": "system-ui, -apple-system, sans-serif"
    }, title));
    if (sub) {
      g.appendChild(el("text", {
        x: cx, y: cy + (compact ? 12 : 14), fill: cssVar("--ink-2"), "text-anchor": "middle",
        "font-size": compact ? "10.3" : "11", "font-weight": "500",
        "font-family": "system-ui, -apple-system, sans-serif"
      }, sub));
    }
  }

  function renderNode(node, mask) {
    var v = NODE_VARS[node.kind] || NODE_VARS.code;
    var isCurrent = mask && mask.currentNode === node.id;
    var isVisited = mask && mask.visitedNodes[node.id];
    var opacity = mask ? (isVisited ? "1" : "0.22") : "1";

    var g = el("g", {
      opacity: opacity,
      filter: isCurrent ? "url(#active-glow)" : "url(#shadow)"
    });
    var x = node.x - node.w / 2, y = node.y - node.h / 2, w = node.w, h = node.h;
    var strokeColor = isCurrent ? cssVar("--glow") : cssVar(v.bd);
    var strokeWidth = isCurrent ? "3.2" : "1.9";

    if (node.kind === "input") {
      g.appendChild(el("rect", {
        x: x, y: y, width: w, height: h, rx: h / 2,
        fill: cssVar(v.bg), stroke: strokeColor, "stroke-width": strokeWidth
      }));
      textBlock(g, node.x, node.y + 1, node.title, node.sub, v.ink, false);
    } else if (node.kind === "dec") {
      var pts = [[node.x, y], [x + w, node.y], [node.x, y + h], [x, node.y]]
        .map(function (p) { return p.join(","); }).join(" ");
      g.appendChild(el("polygon", {
        points: pts, fill: cssVar(v.bg), stroke: strokeColor,
        "stroke-width": strokeWidth, "stroke-linejoin": "round"
      }));
      textBlock(g, node.x, node.y, node.title, node.sub, v.ink, true);
    } else if (node.kind === "data") {
      var ry = 8;
      var body = ["M", x, y + ry, "A", w / 2, ry, 0, 0, 1, x + w, y + ry, "L", x + w, y + h - ry,
        "A", w / 2, ry, 0, 0, 1, x, y + h - ry, "Z"].join(" ");
      g.appendChild(el("path", { d: body, fill: cssVar(v.bg), stroke: strokeColor, "stroke-width": strokeWidth }));
      g.appendChild(el("ellipse", { cx: node.x, cy: y + ry, rx: w / 2, ry: ry, fill: cssVar(v.bg), stroke: strokeColor, "stroke-width": "1.6" }));
      textBlock(g, node.x, node.y + 5, node.title, node.sub, v.ink, false);
    } else {
      g.appendChild(el("rect", {
        x: x, y: y, width: w, height: h, rx: node.kind === "ai" ? 12 : 9,
        fill: cssVar(v.bg), stroke: strokeColor, "stroke-width": strokeWidth,
        "stroke-dasharray": node.kind === "stop" ? "5 3" : null
      }));
      if (node.kind === "ai") {
        g.appendChild(el("rect", { x: x + 1, y: y + 6, width: 5, height: h - 12, rx: 2.5, fill: strokeColor }));
      }
      textBlock(g, node.x + (node.kind === "ai" ? 2 : 0), node.y + 1, node.title, node.sub, v.ink, false);
    }

    if (node.badge) {
      var bw = Math.max(40, node.badge.length * 6.3 + 14);
      var bx = x + w - bw - 8, by = y - 8;
      g.appendChild(el("rect", { x: bx, y: by, width: bw, height: 16, rx: 8, fill: strokeColor }));
      g.appendChild(el("text", {
        x: bx + bw / 2, y: by + 11.2, fill: "#ffffff", "text-anchor": "middle",
        "font-size": "9.2", "font-weight": "700", "letter-spacing": "0.05em",
        "font-family": "system-ui, -apple-system, sans-serif"
      }, node.badge));
    }
    return g;
  }

  function renderEdge(edge, byId, mask) {
    var a = byId[edge.from], b = byId[edge.to];
    if (!a || !b) return null;
    var tone = edge.tone || "main";
    var isCurrent = mask && edge.id && mask.currentEdge === edge.id;
    var isVisited = mask && edge.id && mask.visitedEdges[edge.id];
    var opacity = mask ? (isVisited ? "1" : "0.18") : "1";
    var color = isCurrent ? cssVar("--glow") : cssVar(TONE_VAR[tone] || "--edge-main");

    var auto = autoPorts(a, b);
    var fp = edge.fromPort || auto[0], tp = edge.toPort || auto[1];
    var pts = orthogonalPoints(portPoint(a, fp), portPoint(b, tp), fp, tp, edge.via);
    var d = roundedPathD(pts, 10);

    var g = el("g", { opacity: opacity });
    var path = el("path", {
      d: d, fill: "none", stroke: color,
      "stroke-width": isCurrent ? "3.4" : isVisited ? "2.6" : "1.9",
      "stroke-dasharray": isCurrent ? "9 5" : edge.dashed ? "6 4" : null,
      "stroke-linecap": "round", "stroke-linejoin": "round",
      "marker-end": isCurrent ? "url(#arr-active)" : "url(#arr-" + tone + ")"
    });
    if (isCurrent) path.setAttribute("class", "edge-pulse");
    g.appendChild(path);

    if (edge.label) {
      var lp = edge.labelPos || bestLabelPoint(pts);
      var tw = edge.label.length * 6.2 + 14, th = 18;
      g.appendChild(el("rect", {
        x: lp[0] - tw / 2, y: lp[1] - th / 2, width: tw, height: th, rx: 9,
        fill: cssVar("--pill-bg"), stroke: color, "stroke-opacity": isCurrent ? "0.95" : "0.45", "stroke-width": "1"
      }));
      g.appendChild(el("text", {
        x: lp[0], y: lp[1] + 3.5, fill: tone === "main" && !isCurrent ? cssVar("--ink") : color,
        "text-anchor": "middle", "font-size": "10.5", "font-weight": "600",
        "font-family": "system-ui, -apple-system, sans-serif"
      }, edge.label));
    }
    return g;
  }

  function render() {
    var diagram = DIAGRAMS[state.tab];
    if (!diagram) return;

    while (canvas.firstChild) canvas.removeChild(canvas.firstChild);
    canvas.appendChild(buildDefs());

    var mask = activeMask(diagram);
    updateSimBar(diagram, mask);

    var world = el("g", { id: "world" });
    if (diagram.bands) {
      var bandsG = el("g", { id: "bands" });
      diagram.bands.forEach(function (b) { bandsG.appendChild(renderBand(b, diagram.width)); });
      world.appendChild(bandsG);
    }

    var byId = {};
    diagram.nodes.forEach(function (n) { byId[n.id] = n; });

    var edgesG = el("g", { id: "edges" });
    diagram.edges.forEach(function (e) {
      var eg = renderEdge(e, byId, mask);
      if (eg) edgesG.appendChild(eg);
    });
    world.appendChild(edgesG);

    var nodesG = el("g", { id: "nodes" });
    diagram.nodes.forEach(function (n) { nodesG.appendChild(renderNode(n, mask)); });
    world.appendChild(nodesG);

    canvas.appendChild(world);
    applyTransform();
  }

  function updateSimBar(diagram, mask) {
    if (!diagram.hasSimulator || !mask) {
      simbar.hidden = true;
      return;
    }
    simbar.hidden = false;
    while (simScenarios.firstChild) simScenarios.removeChild(simScenarios.firstChild);
    diagram.scenarios.forEach(function (sc, idx) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "btn" + (idx === state.scenarioIdx ? " active-chip" : "");
      b.textContent = sc.label;
      b.addEventListener("click", function () {
        stopAuto();
        state.scenarioIdx = idx;
        state.stepIdx = 0;
        state.fullPath = false;
        render();
      });
      simScenarios.appendChild(b);
    });
    simStatus.textContent = (state.fullPath ? "Full Path: " : "Step " + mask.stepNum + "/" + mask.total + ": ") + mask.message;
    btnPlay.textContent = state.timer ? "❚❚ Pause" : "▶ Play Path";
  }

  function stopAuto() {
    if (state.timer) {
      clearInterval(state.timer);
      state.timer = null;
    }
  }

  function switchTab(idx) {
    stopAuto();
    state.tab = idx;
    state.stepIdx = 0;
    state.fullPath = false;
    Array.prototype.forEach.call(tabsEl.children, function (btn, i) {
      btn.classList.toggle("active", i === idx);
    });
    render();
    fitView();
  }

  function applyTransform() {
    var world = document.getElementById("world");
    if (world) world.setAttribute("transform", "translate(" + state.tx + " " + state.ty + ") scale(" + state.scale + ")");
    zoomLabel.textContent = Math.round(state.scale * 100) + "%";
  }

  function fitView() {
    var diagram = DIAGRAMS[state.tab];
    if (!diagram) return;
    var rect = viewport.getBoundingClientRect();
    var pad = 26;
    var sx = (rect.width - pad * 2) / diagram.width;
    var sy = (rect.height - pad * 2) / diagram.height;
    state.scale = Math.max(0.18, Math.min(1.25, Math.min(sx, sy)));
    state.tx = (rect.width - diagram.width * state.scale) / 2;
    state.ty = (rect.height - diagram.height * state.scale) / 2;
    applyTransform();
  }

  function zoomAt(factor, cx, cy) {
    var next = Math.max(0.18, Math.min(3.2, state.scale * factor));
    var ratio = next / state.scale;
    state.tx = cx - (cx - state.tx) * ratio;
    state.ty = cy - (cy - state.ty) * ratio;
    state.scale = next;
    applyTransform();
  }

  function exportSvg() {
    var diagram = DIAGRAMS[state.tab];
    if (!diagram) return;
    var clone = canvas.cloneNode(true);
    clone.removeAttribute("class");
    clone.setAttribute("viewBox", "0 0 " + diagram.width + " " + diagram.height);
    clone.setAttribute("width", String(diagram.width));
    clone.setAttribute("height", String(diagram.height));
    var world = clone.querySelector("#world");
    if (world) world.removeAttribute("transform");
    clone.insertBefore(el("rect", { x: 0, y: 0, width: diagram.width, height: diagram.height, fill: cssVar("--bg") }), world);
    var src = '<?xml version="1.0" encoding="UTF-8"?>\n' + new XMLSerializer().serializeToString(clone);
    var blob = new Blob([src], { type: "image/svg+xml;charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = "how-it-works-" + diagram.id + ".svg";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  DIAGRAMS.forEach(function (d, i) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "tab";
    b.textContent = d.tab;
    b.addEventListener("click", function () { switchTab(i); });
    tabsEl.appendChild(b);
  });

  btnPrev.addEventListener("click", function () {
    stopAuto();
    state.fullPath = false;
    state.stepIdx = Math.max(0, state.stepIdx - 1);
    render();
  });

  btnNext.addEventListener("click", function () {
    stopAuto();
    var d = DIAGRAMS[state.tab];
    var steps = (d.scenarios && d.scenarios[state.scenarioIdx].steps) || [];
    state.fullPath = false;
    state.stepIdx = Math.min(steps.length - 1, state.stepIdx + 1);
    render();
  });

  btnAll.addEventListener("click", function () {
    stopAuto();
    state.fullPath = !state.fullPath;
    render();
  });

  btnPlay.addEventListener("click", function () {
    if (state.timer) { stopAuto(); render(); return; }
    var d = DIAGRAMS[state.tab];
    var steps = (d.scenarios && d.scenarios[state.scenarioIdx].steps) || [];
    state.fullPath = false;
    if (state.stepIdx >= steps.length - 1) state.stepIdx = 0;
    render();
    state.timer = setInterval(function () {
      if (state.stepIdx >= steps.length - 1) { stopAuto(); render(); return; }
      state.stepIdx += 1;
      render();
    }, 1500);
    render();
  });

  viewport.addEventListener("pointerdown", function (e) {
    if (e.button !== 0) return;
    state.dragging = true;
    state.sx = e.clientX; state.sy = e.clientY;
    state.stx = state.tx; state.sty = state.ty;
    viewport.classList.add("dragging");
    viewport.setPointerCapture(e.pointerId);
  });
  viewport.addEventListener("pointermove", function (e) {
    if (!state.dragging) return;
    state.tx = state.stx + (e.clientX - state.sx);
    state.ty = state.sty + (e.clientY - state.sy);
    applyTransform();
  });
  function endDrag(e) {
    if (!state.dragging) return;
    state.dragging = false;
    viewport.classList.remove("dragging");
    if (e.pointerId !== undefined && viewport.hasPointerCapture(e.pointerId)) viewport.releasePointerCapture(e.pointerId);
  }
  viewport.addEventListener("pointerup", endDrag);
  viewport.addEventListener("pointercancel", endDrag);
  viewport.addEventListener("wheel", function (e) {
    e.preventDefault();
    var rect = viewport.getBoundingClientRect();
    zoomAt(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - rect.left, e.clientY - rect.top);
  }, { passive: false });

  btnFit.addEventListener("click", fitView);
  btnIn.addEventListener("click", function () { var r = viewport.getBoundingClientRect(); zoomAt(1.2, r.width / 2, r.height / 2); });
  btnOut.addEventListener("click", function () { var r = viewport.getBoundingClientRect(); zoomAt(1 / 1.2, r.width / 2, r.height / 2); });
  btnSvg.addEventListener("click", exportSvg);
  btnTheme.addEventListener("click", function () {
    state.dark = !state.dark;
    document.documentElement.setAttribute("data-theme", state.dark ? "dark" : "light");
    btnTheme.textContent = state.dark ? "Light" : "Dark";
    render();
  });

  window.addEventListener("keydown", function (e) {
    if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) return;
    var n = parseInt(e.key, 10);
    if (n >= 1 && n <= DIAGRAMS.length) switchTab(n - 1);
    else if (e.key === "0") fitView();
    else if (e.key === "ArrowRight") btnNext.click();
    else if (e.key === "ArrowLeft") btnPrev.click();
  });
  window.addEventListener("resize", fitView);

  if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
    state.dark = true;
    document.documentElement.setAttribute("data-theme", "dark");
    btnTheme.textContent = "Light";
  }
  switchTab(0);
})();
