/* Campaign Desk artifacts: stat tiles, bar charts, the comparison table, the plan, sources and method.
   Shared by the live app and the public demo. It lays out what a turn says and invents no figure. */
(function (D) {
  var el = D.el, append = D.append, isNumber = D.isNumber, cents = D.cents, count = D.count, percent = D.percent;

  /* ---------- facts and citations ---------- */
  D.factText = function (fact) {
    var value = fact.value;
    if (value === null || value === undefined) return fact.status === "pending" ? "Pending" : "Unavailable";
    if (fact.unit === "usd_cents" || fact.unit === "usd_cents_per_outcome") return cents(value);
    if (fact.unit === "percent") return percent(value);
    if (fact.unit === "count") return count(value);
    if (fact.unit === "date") return D.day(value, true);
    return String(value);
  };
  function workings(operands) {
    if (!operands) return "";
    if (isNumber(operands.numerator) && isNumber(operands.denominator)) {
      return count(operands.numerator) + " of " + count(operands.denominator);
    }
    if (isNumber(operands.spend_cents) && isNumber(operands.outcomes)) {
      return cents(operands.spend_cents) + " ÷ " + D.plural(operands.outcomes, "outcome");
    }
    return Object.keys(operands).map(function (key) {
      var cut = /_cents$/.test(key);
      return D.words(key.replace(/_cents$/, "")) + " " + (cut ? cents(operands[key]) : count(operands[key]));
    }).join(", ");
  }
  function numberOf(turn, id) {
    for (var i = 0; i < turn.citations.length; i++) if (turn.citations[i].id === id) return i + 1;
    return 0;
  }
  /* Small numbered squares; each opens the sources at its own record. */
  D.cites = function (turn, ids, row) {
    var seen = {};
    return el("span", { "class": "cites" }, (ids || []).filter(function (id) {
      if (seen[id] || !numberOf(turn, id)) return false;
      seen[id] = true;
      return true;
    }).map(function (id) {
      var n = numberOf(turn, id);
      return el("button", { type: "button", "class": "cite", "data-key": "cite-" + id,
        "aria-label": "Source " + n + ": " + turn.citations[n - 1].kind + " " + id,
        onclick: function (event) { D.openSources(turn, { id: id, row: row, opener: event.currentTarget }); } },
        el("span", {}, String(n)));
    }));
  };

  /* ---------- the source drawer ---------- */
  function sourceItem(turn, c, lit) {
    return el("li", { "class": "source" + (lit ? " lit" : ""), tabindex: "-1" },
      el("span", { "class": "cite-mark", "aria-hidden": "true" }, String(numberOf(turn, c.id))),
      el("div", {},
        el("p", { "class": "source-kind" }, D.sentence(c.kind) + (c.visible_on ? ", visible on " + D.day(c.visible_on, true) : "")),
        el("p", {}, c.excerpt),
        el("p", { "class": "mono quiet" }, c.id + (c.scenario ? " · " + c.scenario : ""))));
  }
  function rowWorkings(row) {
    var limit = isNumber(row.limit_pct)
      ? (row.operator === ">=" ? "at least " : "at most ") + percent(row.limit_pct) + ", equal counts as passing" : "none stated";
    var lines = [
      ["Cost per outcome", isNumber(row.cost_per_outcome_cents)
        ? cents(row.spend_cents) + " ÷ " + D.plural(row.outcomes, "outcome") + " = " + cents(row.cost_per_outcome_cents)
        : D.sentence(row.outcome_status)],
      [row.rate_name ? D.sentence(row.rate_name) : "Rate", isNumber(row.rate_pct)
        ? (isNumber(row.rate_numerator) ? count(row.rate_numerator) + " of " + count(row.rate_denominator) + " = " : "") +
          percent(row.rate_pct)
        : D.sentence(row.rate_status)],
      ["Limit", limit],
      ["Booking cap", isNumber(row.cap_cents) ? cents(row.cap_cents) : "none stated"],
      ["Where", row.region]];
    return el("section", { "class": "workings" }, el("h3", {}, row.ad_label),
      el("dl", {}, lines.map(function (l) { return [el("dt", {}, l[0]), el("dd", {}, l[1])]; })));
  }
  /* A side sheet with the records behind a figure. Escape or Close shuts it and focus goes back. */
  D.openSources = function (turn, options) {
    var wanted = options || {}, opener = wanted.opener || document.activeElement, lit = null;
    var dialog = el("dialog", { "class": "drawer", "aria-labelledby": "drawer-title" });
    var close = el("button", { type: "button", "class": "btn icon", "aria-label": "Close sources",
      onclick: function () { dialog.close(); } }, "×");
    var items = turn.citations.map(function (c) {
      var item = sourceItem(turn, c, c.id === wanted.id);
      if (c.id === wanted.id) lit = item;
      return item;
    });
    append(dialog, el("div", { "class": "drawer-in" },
      el("header", {}, el("h2", { id: "drawer-title" }, "Sources"), close),
      wanted.row ? rowWorkings(wanted.row) : null,
      wanted.extra || null,
      items.length ? el("ol", { "class": "sources" }, items) : el("p", {}, "This answer cites no record.")));
    dialog.addEventListener("close", function () {
      dialog.remove();
      if (opener && opener.isConnected) opener.focus();
    });
    dialog.addEventListener("click", function (event) { if (event.target === dialog) dialog.close(); });
    document.body.appendChild(dialog);
    dialog.showModal();
    if (lit) {
      lit.setAttribute("aria-current", "true");
      lit.focus();
      lit.scrollIntoView({ block: "nearest" });
    } else close.focus();
  };

  /* ---------- stat tiles ---------- */
  function sum(list) { return list.reduce(function (total, a) { return total + a.amount_cents; }, 0); }
  function cheapestOf(rows) {
    return rows.filter(function (r) { return isNumber(r.cost_per_outcome_cents); })
      .sort(function (a, b) { return a.cost_per_outcome_cents - b.cost_per_outcome_cents; })[0];
  }
  function twin(row, rows) {
    return rows.some(function (r) { return r !== row && r.ad_label === row.ad_label && r.region === row.region; });
  }
  function placed(row, rows) {
    var places = rows.map(function (r) { return r.region; }).filter(function (p, i, all) { return all.indexOf(p) === i; });
    var name = places.length > 1 || twin(row, rows) ? row.ad_label + ", " + row.region : row.ad_label;
    return twin(row, rows) ? name + " (" + row.scope_id + ")" : name;
  }
  /* Bookable is more than passing: eligible, nothing blocking it and a cap above zero. */
  function bookable(r) { return r.eligible && !(r.blocked || []).length && r.cap_cents !== 0; }
  function tileData(turn) {
    var headline = turn.facts.filter(function (f) { return f.group === "headline"; });
    function fromFact(f) {
      var note = [workings(f.operands), f.status === "confirmed" || f.status === "derived" ? "" : D.words(f.status)];
      return { label: f.label, value: D.factText(f), note: note.filter(Boolean).join(" · "), sources: f.sources };
    }
    if (headline.length) return headline.slice(0, 4).map(fromFact);
    if (turn.plan) {
      var booked = turn.plan.allocations.length;
      return [{ label: "Funded", lead: true, value: cents(sum(turn.plan.allocations)), note: booked ? D.plural(booked, "booking") : "nothing booked" },
        { label: "Held", value: cents(turn.plan.held_cents), note: "not spent" },
        { label: "Budget", value: cents(turn.plan.budget_cents),
          note: turn.context && turn.context.origins.budget_cents === "user" ? "set by you" : "" }];
    }
    if (turn.rows.length) {
      var cheap = cheapestOf(turn.rows);
      var passing = cheapestOf(turn.rows.filter(function (r) { return r.meets_limit === true && bookable(r); }));
      var out = [];
      if (cheap) {
        out.push({ label: "Cheapest per outcome", value: cents(cheap.cost_per_outcome_cents), note: placed(cheap, turn.rows) +
          (cheap.meets_limit === false ? ", misses the limit" : cheap.meets_limit === true ? ", within the limit" : "") +
          (bookable(cheap) ? "" : ", cannot be booked") });
        out.push({ label: "Cheapest you can book", lead: !!passing, value: passing ? cents(passing.cost_per_outcome_cents) : "None",
          note: passing ? placed(passing, turn.rows) : "no option both passes and can be booked" });
      }
      out.push({ label: "Options compared", value: count(turn.rows.length), note: "one ad in one place each" });
      return out;
    }
    if (turn.ads.length) {
      var formats = turn.ads.map(function (a) { return a.format; }).filter(function (f, i, all) { return all.indexOf(f) === i; });
      return [{ label: "Ads listed", value: count(turn.ads.length), note: "with delivery history" },
        { label: "Formats", value: count(formats.length), note: formats.join(", ") }];
    }
    return turn.facts.slice(0, 4).map(fromFact);
  }
  function tiles(turn) {
    var data = tileData(turn);
    if (!data.length) return null;
    return el("ul", { "class": "tiles" }, data.map(function (t) {
      return el("li", { "class": t.lead ? "lead" : null }, el("span", { "class": "tile-label" }, t.label), el("b", { "class": "tile-value" }, t.value),
        el("span", { "class": "tile-note" }, t.note, t.sources ? D.cites(turn, t.sources) : null));
    }));
  }

  /* ---------- bar charts ---------- */
  function niceTop(value) {
    if (!(value > 0)) return 1;
    var unit = Math.pow(10, Math.floor(Math.log(value) / Math.LN10));
    var steps = [1, 2, 2.5, 4, 5, 8, 10];
    for (var i = 0; i < steps.length; i++) if (value <= steps[i] * unit + 1e-9) return steps[i] * unit;
    return 10 * unit;
  }
  /* Horizontal bars from zero. A value that is not there is said in words, never drawn as a zero bar. */
  function barChart(chart) {
    function at(value) { return D.share(value, chart.top) + "%"; }
    var list = el("ul", { "class": "bars" }, chart.rows.map(function (row) {
      var known = isNumber(row.value);
      var item = el("li", { "class": "bar-row", tabindex: "0" },
        el("span", { "class": "bar-name" }, row.label, row.sub ? el("small", {}, row.sub) : null),
        known ? el("span", { "class": "bar-track", "aria-hidden": "true" },
          el("i", { "class": "bar-fill", style: "width:" + at(row.value) }),
          isNumber(row.limit) ? el("i", { "class": "bar-limit", style: "left:" + at(row.limit) }) : null)
          : el("span", { "class": "bar-none" }, row.missing),
        el("span", { "class": "bar-value" }, el("b", {}, known ? row.text : "No value"), row.note ? el("small", {}, row.note) : null),
        el("span", { "class": "tip", "aria-hidden": "true" }, el("b", {}, row.label),
          row.tip.map(function (line) { return el("span", {}, line); })));
      item.addEventListener("keydown", function (event) {
        if (event.key !== "Escape" || item.classList.contains("quiet-tip")) return;
        item.classList.add("quiet-tip");
        event.preventDefault();
      });
      ["blur", "mouseleave"].forEach(function (name) {
        item.addEventListener(name, function () { item.classList.remove("quiet-tip"); });
      });
      return item;
    }));
    /* With nothing measured there is no scale to draw: the rows say why, in words. */
    var drawn = chart.rows.some(function (row) { return isNumber(row.value); });
    var limit = drawn && isNumber(chart.limit) ? el("div", { "class": "bar-row limit-head", "aria-hidden": "true" }, el("span", {}),
      el("span", { "class": "limit-track" }, el("span", { "class": "limit-pill",
        style: "left:" + at(chart.limit) + ";transform:translateX(-" + at(chart.limit) + ")" }, chart.limitLabel)),
      el("span", {})) : null;
    return el("figure", { "class": "chart" },
      el("figcaption", {}, el("h3", {}, chart.title), chart.sub ? el("p", { "class": "quiet" }, chart.sub) : null),
      limit, list,
      drawn ? el("div", { "class": "bar-row scale", "aria-hidden": "true" }, el("span", {}),
        el("span", { "class": "scale-ends" }, el("span", {}, chart.format(0)), el("span", {}, chart.format(chart.top))),
        el("span", {})) : null,
      drawn ? el("ul", { "class": "legend" }, el("li", {}, el("i", { "class": "key dot", "aria-hidden": "true" }), chart.legend),
        chart.limitLabel ? el("li", {}, el("i", { "class": "key dash", "aria-hidden": "true" }), "Limit") : null) : null);
  }
  D.barChart = barChart;
  D.niceTop = niceTop;
  function same(values) { return values.every(function (v) { return v === values[0]; }) ? values[0] : null; }
  function costChart(turn) {
    var rows = turn.rows;
    var top = niceTop(Math.max.apply(null, rows.map(function (r) { return r.cost_per_outcome_cents || 0; })));
    return barChart({ title: "Cost per outcome", sub: turn.context && turn.context.objective ? D.sentence(turn.context.objective) : "",
      top: top, format: cents, legend: "Cost per outcome, lower is cheaper",
      rows: rows.map(function (r) {
        var known = isNumber(r.cost_per_outcome_cents);
        return { label: placed(r, rows), value: r.cost_per_outcome_cents, text: known ? cents(r.cost_per_outcome_cents) : "",
          note: known ? "" : D.words(r.outcome_status), missing: D.sentence(D.words(r.outcome_status)),
          tip: [r.region, "Spent " + cents(r.spend_cents), "Outcomes " + count(r.outcomes),
            known ? cents(r.cost_per_outcome_cents) + " per outcome" : "Result " + D.words(r.outcome_status)] };
      }) });
  }
  function rateChart(turn) {
    var rows = turn.rows.filter(function (r) { return isNumber(r.rate_pct) || isNumber(r.limit_pct); });
    if (!rows.length) return null;
    var names = same(rows.map(function (r) { return r.rate_name; }));
    var limit = same(rows.map(function (r) { return r.limit_pct; }));
    var operator = same(rows.map(function (r) { return r.operator; })) || "<=";
    var bound = operator === ">=" ? "At least " : "At most ";
    var highest = Math.max.apply(null, rows.map(function (r) { return Math.max(r.rate_pct || 0, 1.25 * (r.limit_pct || 0)); }));
    return barChart({ title: D.sentence(names || "rate"), top: Math.min(100, niceTop(highest)), format: percent,
      sub: isNumber(limit) ? bound + percent(limit) + " passes, equal included" : "Each option has its own limit",
      legend: D.sentence(names || "rate"), limit: limit,
      limitLabel: isNumber(limit) ? bound + percent(limit) : "Limit",
      rows: rows.map(function (r) {
        var known = isNumber(r.rate_pct);
        var verdict = r.meets_limit === true ? "Passes" : r.meets_limit === false ? "Fails" : D.sentence(D.words(r.rate_status));
        var counts = isNumber(r.rate_numerator) && isNumber(r.rate_denominator)
          ? count(r.rate_numerator) + " of " + count(r.rate_denominator) : "";
        return { label: placed(r, rows), value: r.rate_pct, limit: r.limit_pct, text: known ? percent(r.rate_pct) : "",
          note: [counts, verdict.toLowerCase()].filter(Boolean).join(", "), missing: D.sentence(D.words(r.rate_status)),
          tip: [r.region, counts ? counts + (known ? " = " + percent(r.rate_pct) : "") : "Counts not reported",
            isNumber(r.limit_pct) ? (r.operator === ">=" ? "At least " : "At most ") + percent(r.limit_pct) : "No limit stated",
            verdict] };
      }) });
  }

  /* ---------- the comparison table ---------- */
  function verdictPill(r) {
    if (!r.eligible) return D.chip("Not eligible", "hide");
    if (r.meets_limit === true) return D.chip("Passes", "pass");
    if (r.meets_limit === false) return D.chip("Fails", "fail");
    return D.chip(D.sentence(D.words(r.rate_status)), "wait");
  }
  function cell(label, main, small, extra) {
    return el("td", { "data-label": label }, el("div", {}, main, small ? el("small", {}, small) : null, extra || null));
  }
  function comparisonTable(turn) {
    var names = same(turn.rows.map(function (r) { return r.rate_name; })) || "rate";
    var head = ["Ad", "Cost per outcome", D.sentence(names), "Limit check", "Sources"];
    return el("section", { "class": "block" }, el("h3", {}, "Side by side"),
      el("table", { "class": "compare" },
        el("thead", {}, el("tr", {}, head.map(function (h) { return el("th", { scope: "col" }, h); }))),
        el("tbody", {}, turn.rows.map(function (r) {
          return el("tr", {},
            cell(head[0], el("b", {}, r.ad_label),
              [r.region, r.format, r.ad_id, twin(r, turn.rows) ? r.scope_id : ""].filter(Boolean).join(" · ")),
            cell(head[1], isNumber(r.cost_per_outcome_cents) ? cents(r.cost_per_outcome_cents) : D.sentence(D.words(r.outcome_status)),
              cents(r.spend_cents) + " spent, " + (isNumber(r.outcomes) ? D.plural(r.outcomes, "outcome") : "outcomes not reported")),
            cell(head[2], isNumber(r.rate_pct) ? percent(r.rate_pct) : D.sentence(D.words(r.rate_status)),
              isNumber(r.rate_numerator) ? count(r.rate_numerator) + " of " + count(r.rate_denominator) : ""),
            cell(head[3], verdictPill(r), (r.blocked || []).join("; ")),
            cell(head[4], D.cites(turn, r.sources, r)));
        }))));
  }

  /* ---------- the plan ---------- */
  var DRAFTED = { code: "Drafted by code", model: "Drafted by the model", fixture: "Precomputed from the sample rule" };
  function planCard(turn, plan, heading) {
    var funded = sum(plan.allocations);
    var parts = plan.allocations.map(function (a, i) {
      return el("i", { "class": i % 2 ? "seg f2" : "seg f1", style: "width:" + D.share(a.amount_cents, plan.budget_cents) + "%" });
    });
    parts.push(el("i", { "class": "seg u", style: "width:" + D.share(plan.held_cents, plan.budget_cents) + "%" }));
    return el("section", { "class": "card plan" }, el("h3", {}, heading),
      plan.budget_cents === 0 ? el("p", {}, "No rollout budget.")
        : el("div", { "class": "split-bar", role: "img",
          "aria-label": cents(funded) + " funded and " + cents(plan.held_cents) + " held, of " + cents(plan.budget_cents) }, parts),
      el("p", { "class": "plan-sum" }, el("b", {}, cents(funded)), " funded · ", el("b", {}, cents(plan.held_cents)),
        " held · " + cents(plan.budget_cents) + " budget"),
      plan.allocations.length ? el("ul", { "class": "allocations" }, plan.allocations.map(function (a) {
        return el("li", {}, el("b", { "class": "amount" }, cents(a.amount_cents)),
          el("div", {}, el("p", {}, a.ad_label + " · " + a.region, D.cites(turn, a.sources)),
            a.reason ? el("p", { "class": "quiet" }, a.reason) : null));
      })) : el("p", {}, "Nothing is booked. The money stays held."),
      el("p", { "class": "quiet" }, (DRAFTED[plan.drafted_by] || D.words(plan.drafted_by)) + ". A plan is a proposal: nothing is bought."));
  }

  /* ---------- several decisions fit the words: each one's plan, side by side ---------- */
  function figure(value, show, status) { return isNumber(value) ? show(value) : D.sentence(D.words(status)); }
  function alternativeTable(turn, rows) {
    var rate = same(rows.map(function (r) { return r.rate_name; })) || "rate";
    var head = ["Ad", "Confirmed", "Cost each", D.sentence(D.words(rate))];
    return el("table", { "class": "compare" },
      el("thead", {}, el("tr", {}, head.map(function (h) { return el("th", { scope: "col" }, h); }))),
      el("tbody", {}, rows.map(function (r) {
        return el("tr", {},
          cell(head[0], el("b", {}, r.ad_label), r.region),
          cell(head[1], figure(r.outcomes, count, r.outcome_status)),
          cell(head[2], figure(r.cost_per_outcome_cents, cents, r.outcome_status)),
          cell(head[3], figure(r.rate_pct, percent, r.rate_status), null, verdictPill(r)));
      })));
  }
  D.alternativeCards = function (turn) {
    var list = (turn.agent && turn.agent.alternatives) || [];
    if (!list.length) return null;
    return el("div", { "class": "alternatives" }, list.map(function (a) {
      var card = planCard(turn, a.plan, a.label);
      if (a.rows.length) card.appendChild(alternativeTable(turn, a.rows));
      if (a.notes.length) card.appendChild(el("ul", { "class": "points" }, a.notes.map(function (n) { return el("li", {}, n); })));
      return card;
    }));
  };

  /* ---------- changes, ads, method ---------- */
  D.deltaBlock = function (turn, key) {
    if (!turn.delta.length) return null;
    var id = "delta-" + turn.turn_id + "-" + key;
    var body = el("div", { id: id, hidden: true },
      el("table", { "class": "delta" },
        el("thead", {}, el("tr", {}, ["What", "Before", "After"].map(function (h) { return el("th", { scope: "col" }, h); }))),
        el("tbody", {}, turn.delta.map(function (d) {
          return el("tr", {}, el("th", { scope: "row" }, d.label), el("td", {}, d.before), el("td", {}, d.after));
        }))));
    var button = el("button", { type: "button", "class": "btn light", "aria-expanded": "false", "aria-controls": id,
      "data-key": "delta-" + key }, "Compare with previous");
    button.addEventListener("click", function () {
      body.hidden = !body.hidden;
      button.setAttribute("aria-expanded", String(!body.hidden));
    });
    return el("div", { "class": "block" }, button, body);
  };
  D.adGallery = function (turn, ads) {
    return el("section", { "class": "block" }, el("h3", {}, "Ads"),
      el("p", { "class": "quiet" }, "These have delivery history. History is not eligibility to book."),
      el("ul", { "class": "ads" }, ads.map(function (a) {
        return el("li", { "class": "card ad" },
          el("p", { "class": "ad-top" }, el("b", {}, a.ad_label), D.chip(D.sentence(a.format), "hide")),
          a.ad_copy ? el("p", { "class": "ad-copy" }, a.ad_copy) : null,
          a.cta ? el("p", { "class": "quiet" }, "Button: " + a.cta) : null,
          el("p", { "class": "quiet" }, [a.regions.join(", "), a.deliveries ? D.plural(a.deliveries, "delivery report") : "",
            a.scenarios ? D.plural(a.scenarios, "decision snapshot") : ""].filter(Boolean).join(" · ")),
          a.note ? el("p", { "class": "quiet" }, a.note) : null,
          el("p", { "class": "mono quiet" }, a.ad_id));
      })));
  };
  var CHECK = { pass: ["Passed", "pass"], fail: ["Failed", "fail"], warn: ["Look at this", "wait"], not_run: ["Not checked", "hide"] };
  var STAGE = { ran: ["Done", "✓"], skipped: ["Skipped", "–"], cached: ["From cache", "≡"], failed: ["Failed", "×"] };
  D.usageWords = function (usage) {
    if (usage.mode === "replay") return "precomputed, no model call";
    var cost = !isNumber(usage.cost_usd) ? "cost unknown" : usage.cost_usd === 0 ? "no cost" : "cost " + D.money(usage.cost_usd, 4);
    return D.plural(usage.calls, "model call") + " · " + cost;
  };
  /* "Show work": the steps that ran, the steps that did not, and what was checked. */
  D.stepTrail = function (turn) {
    var steps = turn.stages.map(function (s) {
      var kind = STAGE[s.status] || [D.words(s.status), "·"];
      return el("li", { "class": "step " + s.status }, el("span", { "class": "tick", "aria-hidden": "true" }, kind[1]),
        el("div", {}, el("p", { "class": "step-name" }, D.words(s.name), el("span", {}, kind[0])),
          s.detail ? el("p", { "class": "quiet" }, s.detail) : null));
    }).concat(turn.checks.map(function (c) {
      var kind = CHECK[c.status] || [D.words(c.status), "hide"];
      var tick = c.status === "pass" ? "✓" : c.status === "fail" ? "×" : c.status === "warn" ? "!" : "–";
      return el("li", { "class": "step check " + c.status }, el("span", { "class": "tick", "aria-hidden": "true" }, tick),
        el("div", {}, el("p", { "class": "step-name" }, "Check: " + D.words(c.name), el("span", {}, kind[0])),
          c.detail ? el("p", { "class": "quiet" }, c.detail) : null));
    }));
    return steps.length ? el("ol", { "class": "trail" }, steps) : el("p", { "class": "quiet" }, "No steps were recorded for this answer.");
  };
  function method(turn) {
    var sources = turn.citations.map(function (c) { return sourceItem(turn, c, false); });
    var facts = turn.facts.map(function (f) {
      var how = workings(f.operands);
      return el("li", {}, el("p", {}, f.label + ": ", el("b", {}, D.factText(f)), " ", D.chip(D.words(f.status), "hide"),
        D.cites(turn, f.sources)), how ? el("p", { "class": "quiet" }, how) : null);
    });
    var about = [["Mode", turn.usage.mode === "replay" ? "Precomputed example" : D.sentence(turn.usage.mode)],
      ["Model use", D.usageWords(turn.usage)], ["Data version", turn.data_version || "not stated"]];
    return [el("section", { "class": "block" }, el("h3", {}, "Sources"),
        sources.length ? el("ol", { "class": "sources" }, sources) : el("p", { "class": "quiet" }, "No record is cited.")),
      facts.length ? el("section", { "class": "block" }, el("h3", {}, "Figures and how they were worked out"),
        el("ul", { "class": "facts-list" }, facts)) : null,
      el("section", { "class": "block" }, el("h3", {}, "Steps and checks"), D.stepTrail(turn),
        el("p", { "class": "quiet" }, "Passing the checks does not mean this is the best possible choice.")),
      el("dl", {}, about.map(function (p) { return [el("dt", {}, p[0]), el("dd", {}, p[1])]; }))];
  }

  /* ---------- the artifact: a card in the conversation and the panel it opens ---------- */
  /* An agent answer shows its own figures, so it has a panel only for a comparison, a plan or an ad list. */
  D.hasArtifact = function (turn) {
    var made = turn.rows.length || turn.plan || turn.ads.length;
    return !!(made || (!turn.agent && (turn.facts.length || turn.delta.length)));
  };
  /* Whether the panel opens by itself: not when the answer already draws its picture. */
  D.opensItself = function (turn) { return D.hasArtifact(turn) && !(turn.agent && turn.agent.visual); };
  D.artifactKind = function (turn) {
    if (turn.plan) return turn.rows.length ? "Plan and comparison" : "Plan";
    return turn.rows.length ? "Comparison" : turn.ads.length ? "Ad list" : "Figures";
  };
  D.artifactCard = function (turn, open) {
    return el("button", { type: "button", "class": "artifact-card", "aria-expanded": "false", "data-card": turn.turn_id,
      "data-key": "card", onclick: function () { open(turn.turn_id); } },
      el("span", { "class": "icon-tile bars-icon", "aria-hidden": "true" }, el("i", {}), el("i", {}), el("i", {})),
      el("span", {}, el("b", {}, turn.title || D.artifactKind(turn)), el("small", {}, D.artifactKind(turn))));
  };
  D.summaryText = function (turn) {
    var lines = ["Campaign Desk: " + (turn.title || D.artifactKind(turn)), "Question: " + turn.question,
      "Answer: " + (turn.agent ? D.plain(turn.message) : turn.message)];
    if (turn.agent) turn.agent.points.forEach(function (p) { lines.push("  - " + D.plain(p)); });
    var c = turn.context;
    if (c) {
      lines.push("Context: " + [c.client, c.scope, c.as_of ? "as of " + D.day(c.as_of, true) : "", c.objective,
        isNumber(c.limit_pct) ? c.limit_label + " " + percent(c.limit_pct) : ""].filter(Boolean).join(", "));
    }
    if (turn.plan) {
      lines.push("Plan: " + cents(sum(turn.plan.allocations)) + " funded, " + cents(turn.plan.held_cents) + " held, of " +
        cents(turn.plan.budget_cents));
      turn.plan.allocations.forEach(function (a) { lines.push("  " + cents(a.amount_cents) + " " + a.ad_label + ", " + a.region); });
    }
    ((turn.agent && turn.agent.alternatives) || []).forEach(function (a) {
      lines.push(a.label);
      a.plan.allocations.forEach(function (x) { lines.push("  " + cents(x.amount_cents) + " " + x.ad_label + ", " + x.region); });
      a.notes.forEach(function (n) { lines.push("  " + n); });
    });
    turn.warnings.forEach(function (w) { lines.push("Note: " + w); });
    lines.push("How: " + (turn.usage.mode === "replay" ? "precomputed example" : D.sentence(turn.usage.mode)) + ", " +
      D.usageWords(turn.usage));
    return lines.join("\n");
  };

  var panels = 0;
  D.artifactPanel = function (turn, options) {
    var n = ++panels, title = turn.title || D.artifactKind(turn);
    var notes = turn.warnings.length ? el("ul", { "class": "warnings" }, turn.warnings.map(function (w) {
      return el("li", {}, el("b", {}, "Note: "), w);
    })) : null;
    var summary = [notes, tiles(turn), turn.plan ? planCard(turn, turn.plan, "Plan") : null, turn.rows.length ? [costChart(turn), rateChart(turn),
      comparisonTable(turn)] : null, turn.ads.length ? D.adGallery(turn, turn.ads) : null, D.deltaBlock(turn, "panel")];
    var views = [{ key: "summary", label: "Summary", body: summary }, { key: "method", label: "Sources and method", body: method(turn) }];
    var tabs = [], boxes = [];
    function select(key, focus) {
      views.forEach(function (view, i) {
        var on = view.key === key;
        tabs[i].setAttribute("aria-selected", String(on));
        tabs[i].setAttribute("tabindex", on ? "0" : "-1");
        boxes[i].hidden = !on;
        if (on && focus) tabs[i].focus();
      });
      options.onTab(key);
    }
    views.forEach(function (view, i) {
      tabs.push(el("button", { type: "button", role: "tab", id: "tab-" + n + "-" + view.key, "aria-controls": "view-" + n + "-" + view.key,
        onclick: function () { select(view.key); },
        onkeydown: function (event) {
          var step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
          var to = step ? (i + step + views.length) % views.length : event.key === "Home" ? 0 : event.key === "End" ? views.length - 1 : null;
          if (to === null) return;
          event.preventDefault();
          select(views[to].key, true);
        } }, view.label));
      boxes.push(el("div", { role: "tabpanel", id: "view-" + n + "-" + view.key, "aria-labelledby": "tab-" + n + "-" + view.key,
        "class": "tabpanel" }, view.body));
    });
    var panel = el("section", { "class": "panel", "aria-label": title },
      el("header", { "class": "panel-bar" }, el("h2", { tabindex: "-1" }, title),
        D.copyButton(function () { return D.summaryText(turn); }, "Copy answer"),
        el("button", { type: "button", "class": "btn icon", "aria-label": "Close panel", onclick: options.onClose }, "×")),
      el("div", { "class": "tabs", role: "tablist", "aria-label": "Views" }, tabs), boxes);
    select(options.tab === "method" ? "method" : "summary");
    return panel;
  };
})(Desk);
