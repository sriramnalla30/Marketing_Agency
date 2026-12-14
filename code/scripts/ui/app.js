/* Campaign Desk: lays out the data embedded in this page. It computes no metric and writes no file.
   Every value from the data is added as a text node, never parsed as markup. */
"use strict";
(function () {
  var DATA = JSON.parse(document.getElementById("data").textContent);
  var APP = document.getElementById("app");
  var BY_ID = {};
  DATA.cases.forEach(function (c) { BY_ID[c.id] = c; });
  var liveNode = document.getElementById("live");
  var LIVE = liveNode ? JSON.parse(liveNode.textContent) : null; /* present only when serve_ui.py serves the page */
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  /* ---------- small builders ---------- */
  function el(tag, attrs) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      var value = attrs[key];
      if (value === null || value === undefined || value === false) return;
      if (key === "class") node.className = value;
      else if (key.indexOf("on") === 0) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    });
    for (var i = 2; i < arguments.length; i++) append(node, arguments[i]);
    return node;
  }
  function append(node, kid) {
    if (kid === null || kid === undefined || kid === false) return;
    if (Array.isArray(kid)) kid.forEach(function (k) { append(node, k); });
    else node.appendChild(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  function isNumber(v) { return typeof v === "number" && isFinite(v); }
  function money(v, places) {
    if (!isNumber(v)) return "n/a";
    var p = places === undefined ? (Math.abs(v - Math.round(v)) < 0.005 ? 0 : 2) : places;
    var text = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: p, maximumFractionDigits: p });
    return (v < 0 ? "-$" : "$") + text;
  }
  function count(v) { return isNumber(v) ? v.toLocaleString("en-US", { maximumFractionDigits: 4 }) : "n/a"; }
  function day(iso, withYear) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
    if (!m) return iso || "n/a";
    return MONTHS[Number(m[2]) - 1] + " " + Number(m[3]) + (withYear ? ", " + m[1] : "");
  }
  function at(iso) { return Date.parse(iso + "T00:00:00Z"); }
  function share(part, whole) { return whole > 0 ? Math.max(0, Math.min(100, 100 * part / whole)) : 0; }
  function plural(n, word) { return count(n) + " " + word + (n === 1 ? "" : "s"); }
  var VERDICT_CLASS = { PASS: "pass", WARN: "wait", FAIL: "fail" };
  var SEVERITY_CLASS = { error: "fail", warning: "wait", info: "hide" };
  function chip(text, kind) { return el("span", { "class": "chip " + kind }, text); }
  function verdictChip(c) {
    var errors = c.findings.filter(function (f) { return f.severity === "error"; }).length;
    var warnings = c.findings.filter(function (f) { return f.severity === "warning"; }).length;
    var detail = c.verdict === "FAIL" ? plural(errors, "error") : c.verdict === "WARN" ? plural(warnings, "warning") : "0 errors";
    return chip(c.verdict + ", " + detail, VERDICT_CLASS[c.verdict]);
  }
  function section(id, title, sub) {
    return el("section", { id: id }, el("h2", {}, title), sub ? el("p", { "class": "sub" }, sub) : null);
  }
  function scrollTo(id) {
    var node = document.getElementById(id);
    if (!node) return;
    var lit = APP.querySelector(".evrow.lit");
    if (lit) lit.classList.remove("lit");
    if (node.classList.contains("evrow")) node.classList.add("lit");
    node.scrollIntoView({ block: "start" });
  }
  function idLink(id) {
    return el("button", { type: "button", "class": "idlink", onclick: function () { scrollTo("ev-" + id); } }, id);
  }
  function table(head, rows) {
    return el("div", { "class": "scroll" }, el("table", {},
      el("thead", {}, el("tr", {}, head.map(function (h) { return el("th", { "class": h[1] ? "num" : null, scope: "col" }, h[0]); }))),
      el("tbody", {}, rows.map(function (row) {
        return el("tr", {}, row.map(function (cell, i) { return el("td", { "class": head[i][1] ? "num" : null }, cell); }));
      }))));
  }
  function hbar(value, max, kind, label) {
    return el("span", { "class": "hbar", role: "img", "aria-label": label },
      el("i", { "class": kind || null, style: "width:" + share(value, max) + "%" }));
  }
  function stackedBar(parts, total, label, small) {
    return el("div", { "class": "bar" + (small ? " small" : ""), role: "img", "aria-label": label },
      parts.filter(function (p) { return p.value > 0; }).map(function (p) {
        var width = share(p.value, total);
        return el("div", { "class": "seg " + p.kind, style: "width:" + width + "%" }, !small && width >= 7 ? p.text : "");
      }));
  }
  function legend(parts) {
    return el("ul", { "class": "legend" }, parts.map(function (p) {
      return el("li", {}, el("span", { "class": "key seg " + p.kind, "aria-hidden": "true" }), el("b", {}, p.label), " ", p.note || "");
    }));
  }

  /* ---------- overview ---------- */
  function overview() {
    var o = DATA.overview;
    var money_ = [
      { value: o.funded, kind: "f1", text: money(o.funded), label: money(o.funded), note: "booked" },
      { value: o.held, kind: "u", text: money(o.held), label: money(o.held), note: "held back" }];
    var kinds = ["f1", "k", "n", "f2", "u"];
    var stages = Object.keys(o.stages).sort(function (a, b) { return o.stages[b] - o.stages[a]; }).map(function (name, i) {
      return { value: o.stages[name], kind: kinds[i % kinds.length], text: count(o.stages[name]), label: count(o.stages[name]), note: name };
    });
    var verdicts = [["PASS", "f1", "pass every check"], ["WARN", "ws", "have something to look at"], ["FAIL", "xs", "have an error"]].map(function (v) {
      var n = o.verdicts[v[0]] || 0;
      return { value: n, kind: v[1], text: count(n), label: count(n), note: v[2], verdict: v[0] };
    });
    return [
      el("div", { "class": "hero reveal" },
        el("h1", {}, money(o.funded) + " of " + money(o.budget) + " is booked across " + count(o.funded_cases) + " of " +
          plural(o.cases, "request") + "; " + money(o.held) + " is held back."),
        el("p", { "class": "sub" }, "Run " + (DATA.run_id || "unnamed") + ". Model calls cost " + money(o.cost, 4) + " in total." +
          (o.unread ? " Without a readable decision and not counted above: " + plural(o.unread, "request") + "." : ""))),
      el("section", {}, el("h2", {}, "Where the money went"),
        stackedBar(money_, o.budget, "Booked " + money(o.funded) + ", held " + money(o.held)), legend(money_)),
      el("section", {}, el("h2", {}, "What the evaluator found"),
        stackedBar(verdicts, o.cases, "Verdicts over all requests"), legend(verdicts),
        el("p", { "class": "jump" }, verdicts.filter(function (v) { return v.value; }).map(function (v) {
          return el("a", { href: "#/cases?verdict=" + v.verdict }, "List the " + v.label + " that " + v.note);
        }))),
      el("section", {}, el("h2", {}, "How each plan was reached"),
        stackedBar(stages, o.cases, "Plan stages over all requests"), legend(stages)),
      el("section", {}, el("h2", {}, "What the clients asked for"),
        table([["Objective"], ["Requests", true]], Object.keys(o.objectives).map(function (name) {
          return [el("a", { href: "#/cases?objective=" + encodeURIComponent(name) }, name || "unstated"), count(o.objectives[name])];
        })))];
  }

  /* ---------- case list ---------- */
  function caseCard(c) {
    var parts = c.allocations.map(function (a, i) { return { value: a.usd, kind: i % 2 ? "f2" : "f1", text: "" }; });
    parts.push({ value: c.held, kind: "u", text: "" });
    return el("a", { "class": "card case", href: "#/case/" + c.id },
      el("div", { "class": "top" }, el("span", {}, el("span", { "class": "mono" }, c.id), " " + c.brand + ", " + c.objective_label), verdictChip(c)),
      el("h2", {}, c.headline),
      c.funded === null ? null : stackedBar(parts, c.budget, "Booked " + money(c.funded) + " of " + money(c.budget), true),
      el("p", {}, c.booking + " " + c.stage_label + "."));
  }
  function cases(params) {
    var state = { q: params.get("q") || "", objective: params.get("objective") || "", verdict: params.get("verdict") || "",
      stage: params.get("stage") || "", funded: params.get("funded") || "" };
    var heading = el("h1", {});
    var list = el("div", { "class": "cards" });
    function show() {
      var text = state.q.trim().toLowerCase();
      var found = DATA.cases.filter(function (c) {
        return (!state.objective || c.objective_label === state.objective) &&
          (!state.verdict || c.verdict === state.verdict) && (!state.stage || c.stage_label === state.stage) &&
          (!state.funded || (state.funded === "funded" ? c.funded > 0 : c.funded === 0)) &&
          (!text || (c.id + " " + c.brand + " " + c.campaign + " " + c.question).toLowerCase().indexOf(text) >= 0);
      });
      heading.textContent = found.length === DATA.cases.length ? "All " + plural(found.length, "request")
        : count(found.length) + " of " + plural(DATA.cases.length, "request");
      list.textContent = "";
      append(list, found.map(caseCard));
      if (!found.length) append(list, el("p", {}, "No request matches. Clear a filter to see more."));
    }
    function remember() {
      var query = new URLSearchParams();
      Object.keys(state).forEach(function (k) { if (state[k]) query.set(k, state[k]); });
      try { history.replaceState(null, "", "#/cases" + (String(query) ? "?" + query : "")); } catch (e) { /* file pages may refuse */ }
    }
    function set(key, value) { state[key] = value; remember(); show(); }
    function select(key, label, values) {
      var node = el("select", { onchange: function () { set(key, node.value); } },
        el("option", { value: "" }, "Any"), values.map(function (v) { return el("option", { value: v }, v); }));
      node.value = state[key];
      return el("label", {}, label, node);
    }
    var search = el("input", { type: "search", value: state.q, oninput: function () { set("q", search.value); } });
    show();
    return [el("div", { "class": "hero" }, heading),
      el("div", { "class": "filters" }, el("label", {}, "Search ID, brand or question", search),
        select("objective", "Objective", Object.keys(DATA.overview.objectives)),
        select("verdict", "Verdict", ["PASS", "WARN", "FAIL"]),
        select("stage", "Plan stage", Object.keys(DATA.overview.stages)),
        select("funded", "Money", ["funded", "none"])),
      list];
  }

  /* ---------- one case ---------- */
  function hero(c) {
    var sign = c.guardrail.operator === ">=" ? "at least " : "at most ";
    return el("div", { "class": "hero reveal" },
      el("div", { "class": "eyebrow" }, [c.id, c.brand, c.campaign, c.objective_label].filter(Boolean).join(" · ")),
      el("h1", {}, c.headline),
      el("blockquote", {}, c.question),
      el("div", { "class": "facts" },
        el("div", {}, "Evidence cutoff ", el("b", {}, day(c.as_of, true))),
        c.deadline ? el("div", {}, "Decision deadline ", el("b", {}, day(c.deadline, true))) : null,
        el("div", {}, "Budget ", el("b", {}, money(c.budget))),
        el("div", {}, "Outcome ", el("b", {}, c.outcome)),
        el("div", {}, "Guardrail ", el("b", {}, c.guardrail.name + " " + sign + count(c.guardrail.limit) + "%"))),
      el("div", { "class": "jump" }, [["decision", "Decision"], ["candidates", "Candidates"], ["timeline", "Timeline"],
        ["tests", "Tests and creative"], ["trace", "Agent trace"], ["evidence", "Evidence"], ["evaluator", "Evaluator"]].map(function (s) {
        return el("button", { type: "button", onclick: function () { scrollTo(s[0]); } }, s[1]);
      }), neighbours(c)));
  }
  function neighbours(c) {
    var index = DATA.cases.indexOf(c);
    return [index > 0 ? el("a", { href: "#/case/" + DATA.cases[index - 1].id }, "Previous case") : null,
      index < DATA.cases.length - 1 ? el("a", { href: "#/case/" + DATA.cases[index + 1].id }, "Next case") : null];
  }
  function row(label, value) { return el("div", { "class": "row" }, el("span", {}, label), el("span", {}, value)); }
  function decision(c) {
    var hidden = c.timeline.events.filter(function (e) { return e.kind === "hidden"; });
    var parts = c.allocations.map(function (a, i) {
      var cand = candidate(c, a.ad_id, a.scope_id);
      return { value: a.usd, kind: i % 2 ? "f2" : "f1", text: money(a.usd), label: money(a.usd) + " " + a.ad_id,
        note: scopeName(c, a.scope_id) + (cand && cand.binding.length ? ", equal to " + cand.binding.join(" and ") : "") };
    });
    parts.push({ value: c.held, kind: "u", text: money(c.held), label: money(c.held), note: "unallocated" });
    var node = el("section", { id: "decision" }, el("div", { "class": "decision" },
      el("div", {}, el("p", { "class": "big" }, c.booking), el("p", { "class": "why" }, c.rationale)),
      el("div", { "class": "card verdict" },
        row("Evaluator verdict", verdictChip(c)),
        row("Plan stage", c.stage_label),
        row("Guard findings in review", c.violations.length ? count(c.violations.length) : "None"),
        row("Hidden after cutoff", hidden.length ? hidden.map(function (e, i) { return [i ? ", " : "", idLink(e.id)]; }) : "Nothing"))),
      c.funded === null ? null : el("div", { "class": "budget" },
        stackedBar(parts, c.budget, "Budget of " + money(c.budget) + ": " + parts.map(function (p) { return p.label; }).join(", ")),
        el("div", { "class": "scale" }, el("span", {}, "$0"), el("span", {}, money(c.budget) + " budget")),
        legend(parts.filter(function (p) { return p.value > 0; }))));
    return node;
  }
  function candidate(c, ad, scope) {
    return c.candidates.filter(function (k) { return k.ad_id === ad && k.scope_id === scope; })[0];
  }
  function scopeName(c, id) {
    var found = c.scopes.filter(function (s) { return s.id === id; })[0];
    return found ? found.name : id;
  }
  var PRIMARY = { cost_per_outcome: "Cost per outcome", net_value: "Net value", max_confirmed_outcomes: "Confirmed outcomes" };
  function cellLabel(text) { return el("small", { "class": "clabel", "aria-hidden": "true" }, text); }
  function primaryCell(c, k) {
    var p = k.primary || {};
    if (!isNumber(p.value)) {
      return el("div", {}, cellLabel(PRIMARY[c.objective]), el("div", { "class": "pendingbox" }),
        el("div", { "class": "mval" }, el("b", {}, p.status || "no result")));
    }
    var text = c.objective === "max_confirmed_outcomes" ? count(p.value) : money(p.value, 2);
    var projected = isNumber(k.projected_outcomes) ? "projects " + count(k.projected_outcomes) + " at " + money(k.booking_price) : "";
    return el("div", {}, cellLabel(PRIMARY[c.objective]),
      el("div", { "class": "meter", role: "img", "aria-label": PRIMARY[c.objective] + " " + text },
        el("i", { "class": p.value < 0 ? "bad" : null, style: "width:" + share(Math.abs(p.value), c.cost_scale) + "%" })),
      el("div", { "class": "mval" }, el("b", {}, text), el("span", {}, projected)));
  }
  function guardrailCell(c, k) {
    var s = k.secondary || {};
    if (!isNumber(s.value)) {
      return el("div", {}, cellLabel(c.guardrail.name), el("div", { "class": "pendingbox" }),
        el("div", { "class": "mval" }, el("b", {}, s.status || "not reported"), el("span", {}, s.settles_on ? "settles " + day(s.settles_on) : "")));
    }
    var text = count(s.value) + "%";
    var verdict = s.meets_limit ? "meets" : "misses";
    return el("div", {}, cellLabel(c.guardrail.name),
      el("div", { "class": "meter", role: "img", "aria-label": c.guardrail.name + " " + text + ", " + verdict + " the limit" },
        el("i", { "class": s.meets_limit ? "good" : "bad", style: "width:" + share(s.value, c.rate_scale) + "%" }),
        el("span", { "class": "limit", style: "left:" + share(c.guardrail.limit, c.rate_scale) + "%" })),
      el("div", { "class": "mval" }, el("b", {}, text),
        el("span", {}, isNumber(s.numerator) ? count(s.numerator) + " of " + count(s.denominator) : "")));
  }
  function fundCell(c, k) {
    if (c.funded === null) return el("div", { "class": "fund" }, chip("Unknown", "hide"), el("small", {}, "No readable decision"));
    if (isNumber(k.allocation)) {
      return el("div", { "class": "fund" }, el("b", {}, money(k.allocation)),
        el("small", {}, k.binding.length ? "Equal to " + k.binding.join(" and ") : "Booked"));
    }
    if (!k.reasons.length) {
      return el("div", { "class": "fund" }, chip("Not chosen", "hide"), el("small", {}, "Eligible, but another option was booked or money was held"));
    }
    var waiting = k.reasons.some(function (r) { return r.indexOf("not settled") >= 0; });
    return el("div", { "class": "fund" }, chip("Withheld", waiting ? "wait" : "fail"), el("small", {}, k.reasons.join("; ")));
  }
  function candidates(c) {
    var node = section("candidates", "Every option the agent weighed",
      PRIMARY[c.objective] + " and " + c.guardrail.name + " each on one scale from zero; the dark line is the " +
      count(c.guardrail.limit) + "% limit.");
    append(node, el("div", { "class": "cand-head", "aria-hidden": "true" }, el("div", {}, "Ad"), el("div", {}, PRIMARY[c.objective]),
      el("div", {}, c.guardrail.name), el("div", {}, "Decision")));
    c.scopes.forEach(function (scope) {
      var own = c.candidates.filter(function (k) { return k.scope_id === scope.id; });
      if (!own.length) return;
      append(node, el("div", { "class": "scopegroup" },
        el("div", { "class": "scopename" }, scope.name, el("span", { "class": "mono" }, scope.id + ", " +
          (scope.eligible ? "eligible" : "not eligible") + (isNumber(scope.cap) ? ", cap " + money(scope.cap) : ""))),
        own.map(function (k) {
          return el("div", { "class": "cand" },
            el("div", { "class": "who" }, el("b", {}, k.ad_id + ", " + k.media),
              el("small", {}, (k.deliveries || []).map(function (d, i) { return [i ? ", " : "", idLink(d)]; }),
                " " + money(k.spend_usd) + " spent, " + (isNumber(k.outcomes) ? plural(k.outcomes, "outcome") : "outcomes not reported"))),
            primaryCell(c, k), guardrailCell(c, k), fundCell(c, k));
        })));
    });
    if (!c.candidates.length) append(node, el("p", { "class": "sub" }, "The run recorded no placement for this request."));
    return node;
  }
  function timeline(c) {
    var t = c.timeline, from = at(t.start), span = Math.max(at(t.end) - from, 86400000);
    function x(iso) { return share(at(iso) - from, span); }
    function left(iso) { return "left:calc(" + (6 - 0.12 * x(iso)) + "px + " + x(iso) + "%)"; }
    var node = section("timeline", "What the agent could see on " + day(c.as_of),
      day(t.start, true) + " to " + day(t.end, true) + " on one scale. The hatched zone right of the cutoff line was hidden from the agent.");
    ["Deliveries", "Reports", "Tests and limits"].forEach(function (lane) {
      var groups = {};
      t.events.filter(function (e) { return e.lane === lane; }).forEach(function (e) {
        (groups[e.date + " " + e.kind] = groups[e.date + " " + e.kind] || []).push(e);
      });
      var marks = Object.keys(groups).sort().map(function (key) {
        var events = groups[key], first = events[0];
        var ids = events.length > 3 ? events.slice(0, 2).map(function (e) { return e.id; }).join(", ") + " and " + (events.length - 2) + " more"
          : events.map(function (e) { return e.id; }).join(", ");
        var note = { pending: "pending, ", later: "starts later, ", hidden: "hidden, ", seen: "" }[first.kind];
        return { x: x(first.date), kind: first.kind, title: day(first.date), text: note + ids };
      });
      if (lane === "Tests and limits") {
        marks.push({ x: x(c.as_of), kind: "mark", title: day(c.as_of) + " cutoff", text: "" });
        if (c.deadline) marks.push({ x: x(c.deadline), kind: "mark", title: day(c.deadline) + " deadline", text: "" });
      }
      marks.sort(function (a, b) { return a.x - b.x; });
      var track = el("div", { "class": "track" },
        el("div", { "class": "cutzone", style: left(c.as_of), "aria-hidden": "true" }),
        el("div", { "class": "cut", style: left(c.as_of), "aria-hidden": "true" }),
        marks.map(function (m) {
          return el("div", { "class": "mk", "data-x": m.x }, el("div", { "class": "dot " + m.kind, "aria-hidden": "true" }),
            el("span", {}, el("b", {}, m.title), m.text));
        }));
      append(node, el("div", { "class": "lane" }, el("div", { "class": "lane-name" }, lane), track));
    });
    append(node, el("div", { "class": "axis" }, el("div", {}), el("div", { "class": "ax" }, el("span", {}, day(t.start)), el("span", {}, day(t.end)))));
    return node;
  }
  /* Places the markers on their dates and stacks those whose labels would overlap. */
  function layoutTimeline() {
    APP.querySelectorAll(".track").forEach(function (track) {
      var width = track.clientWidth, rows = [], height = 48;
      var marks = Array.prototype.slice.call(track.querySelectorAll(".mk"));
      marks.forEach(function (mark) {
        mark.style.top = "0px";
        var w = mark.offsetWidth, h = mark.offsetHeight;
        var centre = 6 + (width - 12) * Number(mark.getAttribute("data-x")) / 100;
        var flip = centre + w - 6 > width;
        mark.classList.toggle("r", flip);
        var left = Math.max(0, flip ? centre - w + 6 : centre - 6);
        var line = 0;
        while (rows[line] && rows[line].some(function (used) { return left < used[1] + 4 && left + w > used[0] - 4; })) line++;
        (rows[line] = rows[line] || []).push([left, left + w]);
        mark.style.left = left + "px";
        mark.setAttribute("data-line", line);
        mark.setAttribute("data-h", h);
      });
      var tops = [], top = 0;
      rows.forEach(function (_, line) {
        tops[line] = top;
        top += Math.max.apply(null, marks.filter(function (m) { return Number(m.getAttribute("data-line")) === line; })
          .map(function (m) { return Number(m.getAttribute("data-h")); })) + 6;
      });
      marks.forEach(function (mark) { mark.style.top = tops[Number(mark.getAttribute("data-line"))] + "px"; });
      track.style.height = Math.max(height, top) + "px";
    });
  }
  function fitSegments() {
    APP.querySelectorAll(".bar:not(.small) .seg").forEach(function (seg) {
      seg.classList.remove("tight");
      seg.classList.toggle("tight", seg.scrollWidth > seg.clientWidth);
    });
  }
  function armCard(c, arm) {
    var r = arm.result;
    var title = el("h4", {}, arm.arm_id, r && r.secondary && r.secondary.meets_limit === true ? chip("meets limit", "pass")
      : r && r.secondary && r.secondary.meets_limit === false ? chip("misses limit", "fail") : chip(r ? "not settled" : "not pooled", "wait"));
    var ids = el("small", { "class": "mono" }, (arm.delivery_ids || []).join(", ") +
      (r ? " · " + money(r.spend_usd) + " · " + (isNumber(r.outcomes) ? plural(r.outcomes, "outcome") : "outcomes not reported") : ""));
    if (!r) return el("div", { "class": "card arm" }, title, ids, el("p", { "class": "finding" }, "Its deliveries could not be added together; the finding below reports each one."));
    var p = r.primary || {}, s = r.secondary || {};
    function kv(label, value) { return el("div", { "class": "kv" }, el("small", {}, label), el("b", {}, value)); }
    return el("div", { "class": "card arm" }, title, ids, el("div", { "class": "k" },
      kv(PRIMARY[c.objective], isNumber(p.value) ? (c.objective === "max_confirmed_outcomes" ? count(p.value) : money(p.value, 2)) : p.status),
      kv(c.guardrail.name, isNumber(s.value) ? count(s.value) + "%" : s.status),
      kv("Counts", isNumber(s.numerator) ? count(s.numerator) + "/" + count(s.denominator) : "n/a")));
  }
  function proposal(item) {
    var pairs = [["Arms", [].concat(item.arms || []).join(" · ")], ["Varied", [].concat(item.varied || []).join("; ")],
      ["Held fixed", [].concat(item.held_fixed || []).join("; ")], ["Decision rule", item.decision_rule]];
    if (isNumber(item.estimated_cost_usd)) pairs.push(["Test cost", money(item.estimated_cost_usd)]);
    if (isNumber(item.available_for_test_usd)) pairs.push(["Money left", money(item.available_for_test_usd)]);
    if (typeof item.fits_budget === "boolean") pairs.push(["Fits budget", item.fits_budget ? "Yes" : "No"]);
    return el("div", { "class": "card" }, el("div", { "class": "eyebrow" }, "Proposed test, not yet run"),
      el("dl", {}, pairs.filter(function (p) { return p[1]; }).map(function (p) { return [el("dt", {}, p[0]), el("dd", {}, p[1])]; })));
  }
  function videoStrips(c) {
    var wanted = c.creative.map(function (r) { return r.ad_variant_id || r.source_id; })
      .concat(c.allocations.map(function (a) { return a.ad_id; }));
    var seen = {}, out = [];
    c.segments.forEach(function (s) {
      if (wanted.indexOf(s.ad_id) < 0 || (seen[s.ad_id] && seen[s.ad_id] !== s.delivery_id)) return;
      seen[s.ad_id] = s.delivery_id;
    });
    Object.keys(seen).forEach(function (ad) {
      var parts = c.segments.filter(function (s) { return s.delivery_id === seen[ad]; })
        .sort(function (a, b) { return a.start_ms - b.start_ms; });
      var best = Math.max.apply(null, parts.map(function (s) { return isNumber(s.cta_per_100_starts) ? s.cta_per_100_starts : 0; }));
      out.push(el("h3", {}, "Where " + ad + " earns its clicks"),
        el("p", { "class": "sub" }, ["In ", idLink(seen[ad]), ". Width is each segment's length; height is call-to-action clicks per 100 starts."]),
        el("div", { "class": "strip", role: "img", "aria-label": "Clicks per 100 starts by video segment",
          style: "grid-template-columns:" + parts.map(function (s) { return "minmax(0," + Math.max(s.end_ms - s.start_ms, 1) + "fr)"; }).join(" ") },
        parts.map(function (s) {
          return el("div", { "class": "vs" + (s.cta_per_100_starts === best ? " best" : "") },
            el("i", { style: "height:" + share(s.cta_per_100_starts, best) + "%" }));
        })),
        el("ul", { "class": "vlab" }, parts.map(function (s) {
          return el("li", {}, el("b", {}, s.timestamp + " "), count(s.cta_per_100_starts) + " per 100 (" +
            count(s.cta_clicks) + " of " + count(s.starts) + ")");
        })));
    });
    return out;
  }
  function tests(c) {
    var node = section("tests", "Completed tests, the next one and creative changes");
    c.comparisons.filter(function (k) { return k.status === "analyzed"; }).forEach(function (k) {
      var arms = c.arms.filter(function (a) { return a.comparison_id === k.comparison_id; });
      append(node, [el("h3", {}, idLink(k.comparison_id)),
        el("p", { "class": "sub" }, [].concat(k.varied || []).length ? "Varied: " + [].concat(k.varied).join("; ") +
          ". Held fixed: " + [].concat(k.held_fixed || []).join(" ") : ""),
        el("div", { "class": "two" }, arms.map(function (a) { return armCard(c, a); })),
        el("p", { "class": "finding" }, k.finding)]);
    });
    append(node, videoStrips(c));
    var cards = c.comparisons.filter(function (k) { return k.status !== "analyzed"; }).map(proposal)
      .concat(c.creative.map(function (r) {
        return el("div", { "class": "card" },
          el("div", { "class": "eyebrow" }, "Creative change" + (r.source_id ? ", from " : ""), r.source_id ? idLink(r.source_id) : null),
          el("p", { "class": "finding" }, r.proposed_change),
          el("dl", {}, [["Element", r.element], ["Reference", r.reference], ["Reason", r.reason]].filter(function (p) { return p[1]; })
            .map(function (p) { return [el("dt", {}, p[0]), el("dd", {}, p[1])]; })));
      }));
    if (cards.length) append(node, el("div", { "class": "proposal" }, cards));
    if (!c.comparisons.length && !c.creative.length) {
      append(node, el("p", { "class": "sub" }, "This plan reports no completed test and proposes no change."));
    }
    return node;
  }
  function trace(c) {
    var node = section("trace", "How the agent got here");
    if (c.failure) {
      append(node, el("p", { "class": "finding" }, chip("run failed", "fail"), " " + c.failure +
        ". Nothing was planned, so there are no stages to show."));
      return node;
    }
    var models = c.calls.map(function (k) { return k.model; }).filter(function (m, i, all) { return all.indexOf(m) === i; });
    append(node, el("div", { "class": "legendline" }, el("span", {}, el("i", { "class": "sw code" }), "Code, deterministic, no cost"),
      el("span", {}, el("i", { "class": "sw" }), "Model call" + (models.length ? " (" + models.join(", ") + ")" : ""))));
    append(node, el("ol", { "class": "pipe" }, c.steps.map(function (s, i) {
      return el("li", { "class": "step" + (s.who === "code" ? " code" : "") }, el("div", { "class": "n" }, (i + 1) + " " + s.who),
        el("b", {}, s.title), el("p", {}, s.text));
    })));
    if (c.calls.length) {
      append(node, table([["Call"], ["Model"], ["Tokens in", true], ["Tokens out", true], ["Cost", true], ["From cache"]],
        c.calls.map(function (k) {
          return [k.purpose, k.model, count(k.input_tokens), count(k.output_tokens), money(k.cost_usd, 5), k.cached ? "yes" : "no"];
        })));
    }
    if (c.violations.length) {
      append(node, el("ul", { "class": "findings" }, c.violations.map(function (v) {
        return el("li", {}, chip("sent back", "wait"), el("span", { "class": "mono" }, v.code), el("span", {}, v.message));
      })));
    }
    return node;
  }
  function evidence(c) {
    var hidden = c.timeline.events.filter(function (e) { return e.kind === "hidden"; });
    var node = section("evidence", "Evidence cited", plural(c.evidence.length, "record") + ". Links above jump here.");
    append(node, el("div", { "class": "ev" }, c.evidence.map(function (e) {
      return el("div", { "class": "evrow", id: "ev-" + e.id }, el("span", { "class": "mono" }, e.id), el("span", {}, e.detail));
    }), hidden.map(function (e) {
      return el("div", { "class": "evrow", id: "ev-" + e.id }, el("span", { "class": "mono" }, e.id),
        el("span", {}, chip("not cited, hidden", "hide"), " Published " + day(e.date, true) + ", after the cutoff."));
    })));
    return node;
  }
  function counts(c) {
    function of(s) { return c.findings.filter(function (f) { return f.severity === s; }).length; }
    return el("div", { "class": "checks" }, [["Errors", "error"], ["Warnings", "warning"], ["Info notes", "info"]].map(function (p) {
      return el("div", { "class": "kv" }, el("small", {}, p[0]), el("b", {}, count(of(p[1]))));
    }));
  }
  function findingList(findings) {
    return el("ul", { "class": "findings" }, findings.map(function (f) {
      return el("li", {}, chip(f.severity, SEVERITY_CLASS[f.severity]), el("span", { "class": "mono" }, f.check), el("span", {}, f.message));
    }));
  }
  function oneCase(id) {
    var c = BY_ID[id];
    if (!c) return [el("div", { "class": "hero" }, el("h1", {}, "No request is called " + id + "."),
      el("p", {}, el("a", { href: "#/cases" }, "See all requests")))];
    return [hero(c), decision(c), candidates(c), timeline(c), tests(c), trace(c), evidence(c),
      el("section", { id: "evaluator" }, el("h2", {}, "Evaluator"), counts(c),
        c.findings.length ? findingList(c.findings) : el("p", { "class": "sub" }, "No check raised anything for this request."))];
  }

  /* ---------- evaluator ---------- */
  function evaluator() {
    var e = DATA.evaluator, names = Object.keys(e.checks);
    var max = 1;
    names.forEach(function (n) { max = Math.max(max, e.checks[n].error, e.checks[n].warning, e.checks[n].info); });
    function cell(n, severity, kind) {
      if (e.not_run.indexOf(n) >= 0) return "not run";
      var value = e.checks[n][severity];
      return [count(value), value ? hbar(value, max, kind, n + ": " + value + " " + severity) : null];
    }
    var out = [el("div", { "class": "hero reveal" }, el("h1", {}, plural(e.totals.error || 0, "error") + " and " +
      plural(e.totals.warning || 0, "warning") + " across " + plural(DATA.overview.cases, "request") + "."),
      el("p", { "class": "sub" }, "An error is a wrong figure, reference or limit. A warning is something to look at or that could not be checked."))];
    if (e.file_findings.length) out.push(el("section", {}, el("h2", {}, "The file itself"), findingList(e.file_findings)));
    out.push(el("section", {}, el("h2", {}, "By check"), table([["Check"], ["Errors", true], ["Warnings", true], ["Info", true]],
      names.map(function (n) {
        return [el("span", { "class": "mono" }, n), cell(n, "error", "bad"), cell(n, "warning", "warn"), cell(n, "info", null)];
      }))));
    if (e.sample) {
      var rates = Object.keys(e.sample).filter(function (k) { return k !== "cases" && k !== "differences" && k !== "scored"; });
      out.push(el("section", {}, el("h2", {}, "Agreement with the worked samples"),
        el("p", { "class": "sub" }, plural(e.sample.cases, "sample request") + ", " + plural(e.sample.differences, "difference") +
          ". The reference plans are one reasonable answer each."),
        table([["Measure"], ["Agreement", true]], rates.map(function (k) {
          var v = e.sample[k];
          return [k.replace(/_/g, " "), isNumber(v) ? [count(Math.round(v * 1000) / 10) + "%", hbar(v, 1, null, k)] : "n/a"];
        }))));
    }
    out.push(el("section", {}, el("h2", {}, "Requests to look at first"),
      e.worst.length ? table([["Request"], ["Verdict"], ["First finding"], ["Findings", true]], e.worst.map(function (w) {
        return [el("a", { href: "#/case/" + w.id }, w.id), chip(w.verdict, VERDICT_CLASS[w.verdict]), w.message, count(w.count)];
      })) : el("p", { "class": "sub" }, "Every request passes every check.")));
    return out;
  }

  /* ---------- cost ---------- */
  function cost() {
    var k = DATA.cost, n = DATA.overview.cases;
    var max = Math.max.apply(null, k.by_purpose.map(function (p) { return p.cost; }).concat([0]));
    var tallest = Math.max.apply(null, k.bins.concat([1]));
    function grouped(rows, label, bars) {
      return table([[label], ["Calls", true], ["Tokens in", true], ["Tokens out", true], ["Cost", true]], rows.map(function (p) {
        return [[p.name, bars ? hbar(p.cost, max, null, p.name + " " + money(p.cost, 4)) : null], count(p.calls),
          count(p.input_tokens), count(p.output_tokens), money(p.cost, 4)];
      }));
    }
    function marker(label, value, offset) {
      return el("div", { "class": "mark", style: "left:" + share(value, k.bin_top) + "%;top:" + offset + "px" },
        el("span", {}, label + " " + money(value, 5)));
    }
    return [el("div", { "class": "hero reveal" },
      el("h1", {}, money(k.total, 4) + " for " + plural(k.calls, "model call") + "; a typical request cost " + money(k.p50, 5) + "."),
      el("div", { "class": "facts" },
        el("div", {}, "Calls not from cache ", el("b", {}, money(k.billed, 4))),
        el("div", {}, "Answered from cache ", el("b", {}, count(k.cached))),
        el("div", {}, "Tokens in ", el("b", {}, count(k.input_tokens))),
        el("div", {}, "Tokens out ", el("b", {}, count(k.output_tokens))),
        el("div", {}, "Wall time ", el("b", {}, isNumber(k.wall_seconds) ? count(k.wall_seconds) + " s" : "not recorded for the whole run")),
        k.untraced ? el("div", {}, "Requests without a trace ", el("b", {}, count(k.untraced))) : null,
        k.unpriced ? el("div", {}, "Calls without a price ", el("b", {}, count(k.unpriced))) : null)),
      el("section", {}, el("h2", {}, "By purpose"), grouped(k.by_purpose, "Purpose", true)),
      el("section", {}, el("h2", {}, "Cost per request"),
        el("p", { "class": "sub" }, plural(n, "request") + " in 20 equal steps from $0 to " + money(k.bin_top, 5) + "."),
        el("div", { "class": "hist", role: "img", "aria-label": "Requests by cost, median " + money(k.p50, 5) + ", 95th percentile " + money(k.p95, 5) },
          k.bins.map(function (b) { return el("div", { "class": "col", style: "height:" + share(b, tallest) + "%" }, b ? el("span", {}, count(b)) : null); }),
          marker("median", k.p50, -20), marker("p95", k.p95, -4)),
        el("div", { "class": "scale" }, el("span", {}, "$0"), el("span", {}, money(k.bin_top, 5)))),
      el("section", {}, el("h2", {}, "By model"), grouped(k.by_model, "Model", false))];
  }

  /* ---------- ask (live only) ---------- */
  var talk = { draft: null, turns: [], open: 0, busy: false, error: "" };
  function onAsk() { return location.hash.indexOf("#/ask") === 0; }
  function startFrom(id) {
    var b = LIVE.bases.filter(function (k) { return k.id === id; })[0] || LIVE.bases[0];
    talk.draft = { base: b.id, question: b.question, budget: b.budget, as_of: b.as_of, deadline: b.deadline, limit: b.limit };
  }
  function number(text) { return String(text).trim() === "" ? null : Number(text); }
  function send() {
    if (talk.busy) return;
    var d = talk.draft;
    var query = { base: d.base, question: d.question, budget: number(d.budget), as_of: d.as_of, deadline: d.deadline,
      limit: number(d.limit) };
    talk.busy = true;
    talk.error = "";
    render();
    fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json", "X-Desk-Token": LIVE.token },
      body: JSON.stringify(query) })
      .then(function (reply) {
        return reply.json().then(function (body) {
          if (!reply.ok) throw new Error(body.error || "the question failed (" + reply.status + ")");
          return body;
        });
      })
      .then(function (answer) { talk.turns.unshift(answer); talk.open = 0; })
      .catch(function (problem) { talk.error = problem.message; })
      .then(function () {
        talk.busy = false;
        if (!onAsk()) return;
        render();
        scrollTo(talk.error ? "ask-status" : "answer");
      });
  }
  function field(label, key, kind, more) {
    var input = el("input", { type: kind, value: talk.draft[key], step: kind === "number" ? "any" : null, min: kind === "number" ? "0" : null,
      oninput: function () { talk.draft[key] = input.value; } });
    return el("label", {}, label, input, more);
  }
  function askForm() {
    var pick = el("select", { onchange: function () { startFrom(pick.value); render(); } }, LIVE.bases.map(function (b) {
      return el("option", { value: b.id }, b.id + " · " + b.campaign + " · " + b.objective);
    }));
    pick.value = talk.draft.base;
    var box = el("textarea", { rows: "6", maxlength: "2000", oninput: function () { talk.draft.question = box.value; },
      onkeydown: function (e) { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(); } });
    box.value = talk.draft.question;
    var base = LIVE.bases.filter(function (b) { return b.id === talk.draft.base; })[0];
    return el("form", { "class": "card ask", onsubmit: function (e) { e.preventDefault(); send(); } },
      el("div", { "class": "filters" }, el("label", {}, "Start from request (brings its campaign, places and guardrail)", pick)),
      el("label", { "class": "wide" }, "Your question", box),
      el("div", { "class": "filters" }, field("Budget ($)", "budget", "number"), field("Evidence cutoff", "as_of", "date"),
        field("Decision deadline", "deadline", "date"), field(base.guardrail + " limit (%)", "limit", "number")),
      el("div", { "class": "go" }, el("button", { type: "submit", "class": "run", disabled: talk.busy }, talk.busy ? "Planning…" : "Ask the agent"),
        el("span", { "class": "sub" }, (LIVE.dry_run ? "Dry run: no model is called, so you see the drafted plan."
          : "Each question calls the model.") + " Answers are saved apart from the submitted results. Ctrl+Enter sends.")));
  }
  function answerView(turn) {
    var c = turn["case"];
    var spent = isNumber(c.cost) ? money(c.cost, 5) : "n/a";
    return el("div", { id: "answer", "class": "reveal" },
      el("section", {},
        el("div", { "class": "eyebrow" }, "You asked, from " + c.id),
        el("blockquote", {}, c.question),
        el("h2", { "class": "said" }, c.headline),
        el("div", { "class": "facts" }, el("div", {}, "Budget ", el("b", {}, money(c.budget))),
          el("div", {}, "Cutoff ", el("b", {}, day(c.as_of, true))), el("div", {}, "Cost ", el("b", {}, turn.dry_run ? "no model called" : spent)),
          el("div", {}, "Took ", el("b", {}, count(turn.seconds) + " s")), el("div", {}, verdictChip(c))),
        turn.note ? el("p", { "class": "finding" }, chip("partial", "wait"), " " + turn.note) : null),
      decision(c), candidates(c), timeline(c), tests(c), trace(c), evidence(c),
      el("section", { id: "evaluator" }, el("h2", {}, "What the evaluator found"), counts(c),
        c.findings.length ? findingList(c.findings) : el("p", { "class": "sub" }, "No check raised anything for this answer.")));
  }
  function ask() {
    if (!talk.draft) startFrom("case_01");
    var earlier = talk.turns.map(function (turn, i) { return { turn: turn, i: i }; }).filter(function (t) { return t.i !== talk.open; });
    return [el("div", { "class": "hero" }, el("h1", {}, "Ask the agent to plan a budget."),
        el("p", { "class": "sub" }, "Change the question or the numbers, then see what it books, why, and what the evaluator says.")),
      askForm(),
      el("p", { id: "ask-status", "class": "status", role: "status", "aria-live": "polite" },
        talk.busy ? "Planning. This usually takes a few seconds."
          : talk.error ? [chip("not answered", "fail"), " " + talk.error] : ""),
      talk.turns.length ? answerView(talk.turns[talk.open]) : null,
      earlier.length ? el("section", {}, el("h2", {}, "Other questions this visit"), el("div", { "class": "cards" }, earlier.map(function (t) {
        var c = t.turn["case"];
        return el("button", { type: "button", "class": "card case turn", onclick: function () { talk.open = t.i; render(); scrollTo("answer"); } },
          el("div", { "class": "top" }, el("span", { "class": "mono" }, c.id), verdictChip(c)),
          el("h2", {}, c.headline), el("p", {}, c.question.slice(0, 160)));
      }))) : null];
  }

  /* ---------- routing and theme ---------- */
  function render() {
    var hash = location.hash.replace(/^#\/?/, "");
    var path = hash.split("?")[0], query = new URLSearchParams(hash.split("?")[1] || "");
    var parts = path.split("/");
    var screen = parts[0] || "overview";
    var view = screen === "ask" && LIVE ? ask() : screen === "cases" ? cases(query) : screen === "case" ? oneCase(parts[1])
      : screen === "evaluator" ? evaluator() : screen === "cost" ? cost() : overview();
    APP.textContent = "";
    append(APP, view);
    append(APP, el("footer", {}, "Campaign Desk reads output.csv, run traces and evaluator results; it never writes to them." +
      (LIVE ? " Your own questions are saved under code/runs/live/." : "")));
    document.querySelectorAll(".nav a").forEach(function (a) {
      var target = a.getAttribute("href").replace(/^#\/?/, "") || "overview";
      if (target === screen || (target === "cases" && screen === "case")) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
    document.title = (screen === "case" ? parts[1] : screen) + " · Campaign Desk";
    layoutTimeline();
    fitSegments();
    window.scrollTo(0, 0);
  }
  var toggle = document.getElementById("theme");
  function theme(name) {
    document.documentElement.setAttribute("data-theme", name);
    toggle.textContent = name === "dark" ? "Light" : "Dark";
    toggle.setAttribute("aria-label", "Switch to " + (name === "dark" ? "light" : "dark") + " colours");
  }
  var saved = null;
  try { saved = localStorage.getItem("desk-theme"); } catch (e) { saved = null; }
  theme(saved || (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  toggle.addEventListener("click", function () {
    var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    theme(next);
    try { localStorage.setItem("desk-theme", next); } catch (e) { /* the choice then lasts for this visit */ }
  });
  if (LIVE) {
    var nav = document.querySelector(".nav");
    nav.insertBefore(el("a", { href: "#/ask" }, "Ask"), nav.firstChild);
  }
  window.addEventListener("hashchange", render);
  var pending = null;
  window.addEventListener("resize", function () { clearTimeout(pending); pending = setTimeout(function () { layoutTimeline(); fitSegments(); }, 120); });
  render();
})();
