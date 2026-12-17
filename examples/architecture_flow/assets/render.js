(function () {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var DIAGRAMS = window.ARCHITECTURE_DIAGRAMS || [];

  var canvas = document.getElementById("canvas");
  var viewport = document.getElementById("viewport");
  var tabsEl = document.getElementById("tabs");
  var zoomLabel = document.getElementById("zoom-label");
  var btnFit = document.getElementById("btn-fit");
  var btnIn = document.getElementById("btn-in");
  var btnOut = document.getElementById("btn-out");
  var btnOne = document.getElementById("btn-one");
  var btnSvg = document.getElementById("btn-svg");
  var btnTheme = document.getElementById("btn-theme");

  var state = {
    index: 0,
    scale: 1,
    tx: 0,
    ty: 0,
    dragging: false,
    startX: 0,
    startY: 0,
    startTx: 0,
    startTy: 0,
    dark: false
  };

  var TONE_VAR = {
    main: "--edge-main",
    yes: "--edge-yes",
    branch: "--edge-branch",
    fail: "--edge-fail",
    data: "--edge-data"
  };

  var LANE_STYLE = {
    entry: { fill: "--lane-1", stroke: "--entry-bd", text: "--entry-ink" },
    agent: { fill: "--lane-2", stroke: "--agent-bd", text: "--agent-ink" },
    code: { fill: "--lane-3", stroke: "--code-bd", text: "--code-ink" },
    store: { fill: "--lane-4", stroke: "--store-bd", text: "--store-ink" }
  };

  function el(tag, attrs, text) {
    var node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (attrs[k] !== null && attrs[k] !== undefined) {
          node.setAttribute(k, String(attrs[k]));
        }
      });
    }
    if (text !== undefined && text !== null) {
      node.textContent = text;
    }
    return node;
  }

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function portPoint(node, port) {
    var hw = node.w / 2;
    var hh = node.h / 2;
    if (port === "N") return [node.x, node.y - hh];
    if (port === "S") return [node.x, node.y + hh];
    if (port === "E") return [node.x + hw, node.y];
    if (port === "W") return [node.x - hw, node.y];
    return [node.x, node.y];
  }

  function autoPorts(a, b) {
    var dx = b.x - a.x;
    var dy = b.y - a.y;
    if (Math.abs(dx) >= Math.abs(dy)) {
      return dx >= 0 ? ["E", "W"] : ["W", "E"];
    }
    return dy >= 0 ? ["S", "N"] : ["N", "S"];
  }

  function orthogonalPoints(start, end, fp, tp, via) {
    var pts = [start];
    if (via && via.length) {
      via.forEach(function (p) { pts.push(p); });
    } else {
      var sx = start[0], sy = start[1], ex = end[0], ey = end[1];
      if (Math.abs(sx - ex) > 1 && Math.abs(sy - ey) > 1) {
        var fHoriz = fp === "E" || fp === "W";
        var tHoriz = tp === "E" || tp === "W";
        if (fHoriz && !tHoriz) {
          pts.push([ex, sy]);
        } else if (!fHoriz && tHoriz) {
          pts.push([sx, ey]);
        } else if (fHoriz && tHoriz) {
          var mx = (sx + ex) / 2;
          pts.push([mx, sy], [mx, ey]);
        } else {
          var my = (sy + ey) / 2;
          pts.push([sx, my], [ex, my]);
        }
      }
    }
    pts.push(end);

    // Deduplicate consecutive identical points and collinear intermediate points
    var clean = [];
    pts.forEach(function (p) {
      if (!clean.length || Math.hypot(p[0] - clean[clean.length - 1][0], p[1] - clean[clean.length - 1][1]) > 0.5) {
        clean.push([Math.round(p[0] * 10) / 10, Math.round(p[1] * 10) / 10]);
      }
    });
    var simplified = [];
    for (var i = 0; i < clean.length; i++) {
      if (i > 0 && i < clean.length - 1) {
        var p0 = simplified[simplified.length - 1];
        var p1 = clean[i];
        var p2 = clean[i + 1];
        if ((Math.abs(p0[0] - p1[0]) < 0.5 && Math.abs(p1[0] - p2[0]) < 0.5) ||
            (Math.abs(p0[1] - p1[1]) < 0.5 && Math.abs(p1[1] - p2[1]) < 0.5)) {
          continue;
        }
      }
      simplified.push(clean[i]);
    }
    return simplified;
  }

  function roundedPathD(pts, radius) {
    if (pts.length < 2) return "";
    var d = ["M", pts[0][0], pts[0][1]];
    for (var i = 1; i < pts.length - 1; i++) {
      var p0 = pts[i - 1], p1 = pts[i], p2 = pts[i + 1];
      var d1 = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]);
      var d2 = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
      var r = Math.min(radius, d1 / 2, d2 / 2);
      if (r < 1) {
        d.push("L", p1[0], p1[1]);
        continue;
      }
      var ux1 = (p1[0] - p0[0]) / d1, uy1 = (p1[1] - p0[1]) / d1;
      var ux2 = (p2[0] - p1[0]) / d2, uy2 = (p2[1] - p1[1]) / d2;
      var ax = p1[0] - ux1 * r, ay = p1[1] - uy1 * r;
      var bx = p1[0] + ux2 * r, by = p1[1] + uy2 * r;
      d.push("L", ax, ay, "Q", p1[0], p1[1], bx, by);
    }
    var last = pts[pts.length - 1];
    d.push("L", last[0], last[1]);
    return d.join(" ");
  }

  function bestLabelPoint(pts) {
    if (pts.length === 2) {
      return [(pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2];
    }
    var bestLen = -1;
    var bestMid = [(pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2];
    for (var i = 0; i < pts.length - 1; i++) {
      var len = Math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]);
      // Prefer horizontal or longer segments so labels read naturally
      var horizBonus = Math.abs(pts[i + 1][1] - pts[i][1]) < 1 ? 1.25 : 1.0;
      if (len * horizBonus > bestLen) {
        bestLen = len * horizBonus;
        bestMid = [(pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2];
      }
    }
    return bestMid;
  }

  function buildDefs() {
    var defs = el("defs");
    Object.keys(TONE_VAR).forEach(function (tone) {
      var color = cssVar(TONE_VAR[tone]);
      var marker = el("marker", {
        id: "arrow-" + tone,
        viewBox: "0 0 10 10",
        refX: "8.8",
        refY: "5",
        markerWidth: "7",
        markerHeight: "7",
        orient: "auto-start-reverse"
      });
      marker.appendChild(el("path", {
        d: "M 1.2 1.8 L 8.8 5 L 1.2 8.2 z",
        fill: color
      }));
      defs.appendChild(marker);
    });

    var shadow = el("filter", { id: "card-shadow", x: "-8%", y: "-10%", width: "116%", height: "126%" });
    shadow.appendChild(el("feDropShadow", {
      dx: "0", dy: "2", stdDeviation: "3",
      "flood-color": state.dark ? "#000000" : "#0f172a",
      "flood-opacity": state.dark ? "0.42" : "0.08"
    }));
    defs.appendChild(shadow);
    return defs;
  }

  function renderLane(lane, width) {
    var st = LANE_STYLE[lane.tone] || LANE_STYLE.code;
    var g = el("g", { class: "lane" });
    g.appendChild(el("rect", {
      x: 20, y: lane.y, width: width - 40, height: lane.h, rx: 14,
      fill: cssVar(st.fill),
      stroke: cssVar(st.stroke),
      "stroke-opacity": "0.28",
      "stroke-width": "1.2",
      "stroke-dasharray": "6 5"
    }));
    g.appendChild(el("text", {
      x: 36, y: lane.y + 22,
      fill: cssVar(st.text),
      "font-size": "11",
      "font-weight": "700",
      "letter-spacing": "0.08em",
      "font-family": "system-ui, -apple-system, sans-serif"
    }, lane.label));
    return g;
  }

  function renderNode(node) {
    var g = el("g", { class: "node node-" + node.kind, filter: "url(#card-shadow)" });
    var x = node.x - node.w / 2;
    var y = node.y - node.h / 2;
    var w = node.w;
    var h = node.h;

    if (node.kind === "pill") {
      g.appendChild(el("rect", {
        x: x, y: y, width: w, height: h, rx: h / 2,
        fill: cssVar("--entry-bg"),
        stroke: cssVar("--entry-bd"),
        "stroke-width": "2"
      }));
      textBlock(g, node.x, node.y, node.title, node.sub, "--entry-ink", false);
      return g;
    }

    if (node.kind === "decision") {
      var pts = [
        [node.x, y].join(","),
        [x + w, node.y].join(","),
        [node.x, y + h].join(","),
        [x, node.y].join(",")
      ].join(" ");
      g.appendChild(el("polygon", {
        points: pts,
        fill: cssVar("--decision-bg"),
        stroke: cssVar("--decision-bd"),
        "stroke-width": "2",
        "stroke-linejoin": "round"
      }));
      textBlock(g, node.x, node.y, node.title, node.sub, "--decision-ink", true);
      return g;
    }

    if (node.kind === "store") {
      var ry = 8;
      var body = [
        "M", x, y + ry,
        "A", w / 2, ry, 0, 0, 1, x + w, y + ry,
        "L", x + w, y + h - ry,
        "A", w / 2, ry, 0, 0, 1, x, y + h - ry,
        "Z"
      ].join(" ");
      g.appendChild(el("path", {
        d: body,
        fill: cssVar("--store-bg"),
        stroke: cssVar("--store-bd"),
        "stroke-width": "1.9"
      }));
      g.appendChild(el("ellipse", {
        cx: node.x, cy: y + ry, rx: w / 2, ry: ry,
        fill: cssVar("--store-bg"),
        stroke: cssVar("--store-bd"),
        "stroke-width": "1.6"
      }));
      textBlock(g, node.x, node.y + 5, node.title, node.sub, "--store-ink", false);
      return g;
    }

    var isAgent = node.kind === "agent";
    var isFail = node.kind === "fallback";
    var bgVar = isAgent ? "--agent-bg" : isFail ? "--fallback-bg" : "--code-bg";
    var bdVar = isAgent ? "--agent-bd" : isFail ? "--fallback-bd" : "--code-bd";
    var inkVar = isAgent ? "--agent-ink" : isFail ? "--fallback-ink" : "--code-ink";

    g.appendChild(el("rect", {
      x: x, y: y, width: w, height: h, rx: isAgent ? 11 : 9,
      fill: cssVar(bgVar),
      stroke: cssVar(bdVar),
      "stroke-width": isAgent ? "2" : "1.7",
      "stroke-dasharray": isFail ? "5 3" : null
    }));

    if (isAgent) {
      g.appendChild(el("rect", {
        x: x + 1, y: y + 6, width: 5, height: h - 12, rx: 2.5,
        fill: cssVar(bdVar)
      }));
    }

    if (node.badge) {
      var bw = Math.max(36, node.badge.length * 6.4 + 12);
      var bx = x + w - bw - 8;
      var by = y - 8;
      g.appendChild(el("rect", {
        x: bx, y: by, width: bw, height: 16, rx: 8,
        fill: cssVar(bdVar)
      }));
      g.appendChild(el("text", {
        x: bx + bw / 2, y: by + 11.2,
        fill: "#ffffff",
        "text-anchor": "middle",
        "font-size": "9.2",
        "font-weight": "700",
        "letter-spacing": "0.05em",
        "font-family": "system-ui, -apple-system, sans-serif"
      }, node.badge));
    }

    textBlock(g, node.x + (isAgent ? 2 : 0), node.y + 1, node.title, node.sub, inkVar, false);
    return g;
  }

  function textBlock(g, cx, cy, title, sub, inkVar, compact) {
    var hasSub = Boolean(sub);
    var tY = hasSub ? cy - (compact ? 4 : 6) : cy + 4;
    g.appendChild(el("text", {
      x: cx, y: tY,
      fill: cssVar(inkVar),
      "text-anchor": "middle",
      "font-size": compact ? "11.5" : "12.5",
      "font-weight": "700",
      "font-family": "system-ui, -apple-system, sans-serif"
    }, title));
    if (hasSub) {
      g.appendChild(el("text", {
        x: cx, y: cy + (compact ? 11 : 13),
        fill: cssVar("--ink-muted"),
        "text-anchor": "middle",
        "font-size": compact ? "10" : "10.6",
        "font-weight": "500",
        "font-family": "system-ui, -apple-system, sans-serif"
      }, sub));
    }
  }

  function renderEdge(edge, byId) {
    var a = byId[edge.from];
    var b = byId[edge.to];
    if (!a || !b) return null;

    var tone = edge.tone || "main";
    var color = cssVar(TONE_VAR[tone] || "--edge-main");
    var auto = autoPorts(a, b);
    var fp = edge.fromPort || auto[0];
    var tp = edge.toPort || auto[1];
    var pts = orthogonalPoints(portPoint(a, fp), portPoint(b, tp), fp, tp, edge.via);
    var d = roundedPathD(pts, 10);

    var g = el("g", { class: "edge edge-" + tone });
    g.appendChild(el("path", {
      d: d,
      fill: "none",
      stroke: color,
      "stroke-width": tone === "main" ? "1.8" : "2.0",
      "stroke-dasharray": edge.dashed ? "6 4" : null,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      "marker-end": "url(#arrow-" + tone + ")"
    }));

    if (edge.label) {
      var lp = edge.labelPos || bestLabelPoint(pts);
      var tw = edge.label.length * 6.1 + 14;
      var th = 18;
      g.appendChild(el("rect", {
        x: lp[0] - tw / 2,
        y: lp[1] - th / 2,
        width: tw,
        height: th,
        rx: 9,
        fill: cssVar("--edge-pill"),
        stroke: color,
        "stroke-opacity": "0.45",
        "stroke-width": "1"
      }));
      g.appendChild(el("text", {
        x: lp[0],
        y: lp[1] + 3.5,
        fill: tone === "main" ? cssVar("--ink") : color,
        "text-anchor": "middle",
        "font-size": "10.3",
        "font-weight": "600",
        "font-family": "system-ui, -apple-system, sans-serif"
      }, edge.label));
    }
    return g;
  }

  function renderDiagram(idx) {
    state.index = idx;
    var diagram = DIAGRAMS[idx];
    if (!diagram) return;

    while (canvas.firstChild) canvas.removeChild(canvas.firstChild);
    canvas.appendChild(buildDefs());

    var world = el("g", { id: "world" });
    if (diagram.lanes) {
      var lanesG = el("g", { id: "lanes" });
      diagram.lanes.forEach(function (lane) {
        lanesG.appendChild(renderLane(lane, diagram.width));
      });
      world.appendChild(lanesG);
    }

    var byId = {};
    diagram.nodes.forEach(function (n) { byId[n.id] = n; });

    var edgesG = el("g", { id: "edges" });
    diagram.edges.forEach(function (edge) {
      var eg = renderEdge(edge, byId);
      if (eg) edgesG.appendChild(eg);
    });
    world.appendChild(edgesG);

    var nodesG = el("g", { id: "nodes" });
    diagram.nodes.forEach(function (node) {
      nodesG.appendChild(renderNode(node));
    });
    world.appendChild(nodesG);

    canvas.appendChild(world);
    updateTabs();
    fitView();
  }

  function applyTransform() {
    var world = document.getElementById("world");
    if (world) {
      world.setAttribute("transform", "translate(" + state.tx + " " + state.ty + ") scale(" + state.scale + ")");
    }
    zoomLabel.textContent = Math.round(state.scale * 100) + "%";
  }

  function fitView() {
    var diagram = DIAGRAMS[state.index];
    if (!diagram) return;
    var rect = viewport.getBoundingClientRect();
    var pad = 28;
    var sx = (rect.width - pad * 2) / diagram.width;
    var sy = (rect.height - pad * 2) / diagram.height;
    state.scale = Math.max(0.15, Math.min(1.25, Math.min(sx, sy)));
    state.tx = (rect.width - diagram.width * state.scale) / 2;
    state.ty = (rect.height - diagram.height * state.scale) / 2;
    applyTransform();
  }

  function zoomAt(factor, cx, cy) {
    var next = Math.max(0.15, Math.min(3.5, state.scale * factor));
    var ratio = next / state.scale;
    state.tx = cx - (cx - state.tx) * ratio;
    state.ty = cy - (cy - state.ty) * ratio;
    state.scale = next;
    applyTransform();
  }

  function updateTabs() {
    Array.prototype.forEach.call(tabsEl.children, function (btn, idx) {
      btn.classList.toggle("active", idx === state.index);
    });
  }

  function initTabs() {
    DIAGRAMS.forEach(function (diagram, idx) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "tab";
      btn.textContent = diagram.tab;
      btn.addEventListener("click", function () { renderDiagram(idx); });
      tabsEl.appendChild(btn);
    });
  }

  function exportSvg() {
    var diagram = DIAGRAMS[state.index];
    if (!diagram) return;
    var clone = canvas.cloneNode(true);
    clone.removeAttribute("class");
    clone.setAttribute("viewBox", "0 0 " + diagram.width + " " + diagram.height);
    clone.setAttribute("width", String(diagram.width));
    clone.setAttribute("height", String(diagram.height));
    var world = clone.querySelector("#world");
    if (world) world.removeAttribute("transform");
    var bg = el("rect", {
      x: 0, y: 0, width: diagram.width, height: diagram.height,
      fill: cssVar("--bg")
    });
    clone.insertBefore(bg, clone.firstChild.nextSibling);

    var source = '<?xml version="1.0" encoding="UTF-8"?>\n' + new XMLSerializer().serializeToString(clone);
    var blob = new Blob([source], { type: "image/svg+xml;charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = "campaign-agent-" + diagram.id + ".svg";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function setTheme(dark) {
    state.dark = dark;
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    btnTheme.textContent = dark ? "Light" : "Dark";
    renderDiagram(state.index);
  }

  // Viewport drag & wheel zoom
  viewport.addEventListener("pointerdown", function (e) {
    if (e.button !== 0) return;
    state.dragging = true;
    state.startX = e.clientX;
    state.startY = e.clientY;
    state.startTx = state.tx;
    state.startTy = state.ty;
    viewport.classList.add("dragging");
    viewport.setPointerCapture(e.pointerId);
  });

  viewport.addEventListener("pointermove", function (e) {
    if (!state.dragging) return;
    state.tx = state.startTx + (e.clientX - state.startX);
    state.ty = state.startTy + (e.clientY - state.startY);
    applyTransform();
  });

  function stopDrag(e) {
    if (!state.dragging) return;
    state.dragging = false;
    viewport.classList.remove("dragging");
    if (e.pointerId !== undefined && viewport.hasPointerCapture(e.pointerId)) {
      viewport.releasePointerCapture(e.pointerId);
    }
  }
  viewport.addEventListener("pointerup", stopDrag);
  viewport.addEventListener("pointercancel", stopDrag);

  viewport.addEventListener("wheel", function (e) {
    e.preventDefault();
    var rect = viewport.getBoundingClientRect();
    var factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    zoomAt(factor, e.clientX - rect.left, e.clientY - rect.top);
  }, { passive: false });

  btnFit.addEventListener("click", fitView);
  btnIn.addEventListener("click", function () {
    var rect = viewport.getBoundingClientRect();
    zoomAt(1.2, rect.width / 2, rect.height / 2);
  });
  btnOut.addEventListener("click", function () {
    var rect = viewport.getBoundingClientRect();
    zoomAt(1 / 1.2, rect.width / 2, rect.height / 2);
  });
  btnOne.addEventListener("click", function () {
    var diagram = DIAGRAMS[state.index];
    var rect = viewport.getBoundingClientRect();
    state.scale = 1;
    state.tx = Math.min(28, (rect.width - diagram.width) / 2);
    state.ty = (rect.height - diagram.height) / 2;
    applyTransform();
  });
  btnSvg.addEventListener("click", exportSvg);
  btnTheme.addEventListener("click", function () { setTheme(!state.dark); });

  window.addEventListener("keydown", function (e) {
    if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) return;
    var n = parseInt(e.key, 10);
    if (n >= 1 && n <= DIAGRAMS.length) renderDiagram(n - 1);
    else if (e.key === "0") fitView();
    else if (e.key === "=" || e.key === "+") btnIn.click();
    else if (e.key === "-") btnOut.click();
  });

  window.addEventListener("resize", fitView);

  initTabs();
  if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
    state.dark = true;
    document.documentElement.setAttribute("data-theme", "dark");
    btnTheme.textContent = "Light";
  }
  renderDiagram(0);
})();
