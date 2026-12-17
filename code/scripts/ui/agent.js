/* Campaign Desk, answers of the model agent: the sentence with its fact marks, one picture, the question it asks back
   and "How I got this". Everything shown comes from the turn: this file lays it out and works out no figure. */
(function (D) {
  var el = D.el, append = D.append, isNumber = D.isNumber, count = D.count, cents = D.cents, percent = D.percent;
  var MARK = /(\[F\d+(?:\s*,\s*F\d+)*\])/;

  /* The sentence without its fact marks, for reading aloud, copying and short lists. */
  D.plain = function (text) { return String(text || "").replace(/\s*\[F\d+(?:\s*,\s*F\d+)*\]/g, ""); };

  function factOf(turn, id) {
    for (var i = 0; i < turn.facts.length; i++) if (turn.facts[i].id === id) return turn.facts[i];
    return null;
  }
  function shownValue(fact) { return fact.display || D.factText(fact); }
  function workings(fact) {
    var lines = [["Value", shownValue(fact)], ["Worked out as", fact.formula || "read from the record"],
      ["Status", D.sentence(D.words(fact.status))],
      ["As of", fact.as_of ? D.day(fact.as_of, true) : "every report in the archive"],
      ["Records", (fact.sources || []).join(", ") || "none"]];
    return el("section", { "class": "workings" }, el("h3", {}, fact.id + ": " + fact.label),
      el("dl", {}, lines.map(function (l) { return [el("dt", {}, l[0]), el("dd", {}, l[1])]; })));
  }
  function mark(turn, id) {
    var fact = factOf(turn, id);
    if (!fact) return null;
    return el("button", { type: "button", "class": "cite fact", "data-key": "fact-" + id,
      "aria-label": "Fact " + id + ": " + fact.label + ", " + shownValue(fact),
      onclick: function (event) {
        D.openSources(turn, { id: (fact.sources || [])[0], extra: workings(fact), opener: event.currentTarget });
      } }, el("span", {}, id));
  }
  /* "$6 [F3]." becomes the words, a small mark that opens the fact's records, and the full stop. */
  D.factMarks = function (turn, text) {
    return String(text || "").split(MARK).map(function (part, i) {
      if (i % 2 === 0) return part;
      return part.slice(1, -1).split(",").map(function (id) { return mark(turn, id.trim()); });
    });
  };

  /* ---------- one picture ---------- */
  function formatOf(unit) {
    if (unit === "usd_cents" || unit === "usd_cents_per_outcome") return cents;
    if (unit === "percent") return percent;
    if (unit === "per_100") return function (v) { return count(v) + " per 100"; };
    return count;
  }
  function said(bar) { return bar.status === "confirmed" || bar.status === "derived" ? "" : D.words(bar.status); }
  function barsPicture(v) {
    var limited = isNumber(v.limit);
    var highest = Math.max.apply(null, v.bars.map(function (b) { return b.value; }).concat(limited ? [1.25 * v.limit] : []));
    var top = D.niceTop(highest);
    var label = limited ? "Limit " + v.limit_display : "";
    return D.barChart({ title: v.title || "Compared", top: v.unit === "percent" ? Math.min(100, top) : top,
      format: formatOf(v.unit), legend: v.title || "Value", limit: limited ? v.limit : null, limitLabel: label,
      rows: v.bars.map(function (b) {
        return { label: b.label, value: b.value, limit: limited ? v.limit : null, text: b.display,
          note: [b.note, said(b)].filter(Boolean).join(", "), missing: "No value",
          tip: [b.display, b.note, label, said(b)].filter(Boolean) };
      }) });
  }
  function allocationPicture(v) {
    var total = v.bars.reduce(function (sum, b) { return sum + b.value; }, 0);
    function held(b) { return b.label === "Held back"; }
    return el("section", { "class": "card plan" }, el("h3", {}, v.title),
      total > 0 ? el("div", { "class": "split-bar", role: "img",
        "aria-label": v.bars.map(function (b) { return b.display + " " + b.label; }).join(", ") },
        v.bars.map(function (b, i) {
          return el("i", { "class": held(b) ? "seg u" : i % 2 ? "seg f2" : "seg f1", style: "width:" + D.share(b.value, total) + "%" });
        })) : null,
      el("ul", { "class": "allocations" }, v.bars.map(function (b) {
        return el("li", {}, el("b", { "class": "amount" }, b.display),
          el("div", {}, el("p", {}, b.label), b.note ? el("p", { "class": "quiet" }, b.note) : null));
      })));
  }
  /* Parts of a video in playing order, each as tall as its value. */
  function segmentsPicture(v) {
    var top = Math.max.apply(null, v.bars.map(function (b) { return b.value; }));
    return el("figure", { "class": "chart" }, el("figcaption", {}, el("h3", {}, v.title)),
      el("div", { "class": "strip", "aria-hidden": "true", style: "grid-template-columns:repeat(" + v.bars.length + ",minmax(0,1fr))" },
        v.bars.map(function (b) {
          return el("div", { "class": b.value === top ? "vs best" : "vs" }, el("i", { style: "height:" + D.share(b.value, top) + "%" }));
        })),
      el("ol", { "class": "vlab" }, v.bars.map(function (b) {
        return el("li", {}, el("b", {}, b.display), " " + b.label + (said(b) ? ", " + said(b) : ""));
      })));
  }
  function tablePicture(v) {
    return el("figure", { "class": "chart" }, el("figcaption", {}, el("h3", {}, v.title || "Figures")),
      el("table", { "class": "compare plain" },
        el("thead", {}, el("tr", {}, ["What", "Value", "Worked out as"].map(function (h) { return el("th", { scope: "col" }, h); }))),
        el("tbody", {}, v.bars.map(function (b) {
          return el("tr", {}, el("th", { scope: "row" }, b.label), el("td", {}, b.display), el("td", {}, b.note || said(b)));
        }))));
  }
  D.picture = function (v) {
    if (!v || !v.bars || !v.bars.length) return null;
    var draw = v.type === "allocation" ? allocationPicture : v.type === "segments" ? segmentsPicture
      : v.type === "table" || v.type === "timeline" ? tablePicture : barsPicture;
    return el("div", { "class": "picture" }, draw(v));
  };

  /* ---------- the question the agent asks back ---------- */
  D.askCard = function (turn, options) {
    var locked = !!options.answered || !options.onChoose;
    var chips = turn.agent.options.map(function (o, i) {
      return el("li", {}, el("button", { type: "button", "class": "suggest", "data-key": "option-" + i, disabled: locked,
        onclick: function () { options.onChoose(o.id); } }, o.label));
    });
    if (!locked && options.onElse) {
      chips.push(el("li", {}, el("button", { type: "button", "class": "suggest other", "data-key": "option-else",
        onclick: options.onElse }, "Something else")));
    }
    return el("div", { "class": "card clarify" }, el("p", { "class": "asked" }, turn.question),
      el("h3", {}, turn.title || "Which do you mean?"), el("p", {}, D.factMarks(turn, turn.message)),
      el("ul", { "class": "chips options", "aria-label": "Answers to choose from" }, chips),
      options.answered ? el("p", { "class": "quiet" }, "Answered below.") : null);
  };

  /* ---------- How I got this: the trace of the turn, never the model's own account of it ---------- */
  var STEP = { ran: ["Done", "✓", "ran"], asked: ["Asked you", "?", "ran"], failed: ["Failed", "×", "failed"] };
  var CHECKED = { passed: "Every number matched a fact", rewritten: "A first draft had an unmatched number and was rewritten",
    facts_only: "The wording could not be verified, so only the facts are shown", not_needed: "Not applicable (no figures stated)",
    no_figures: "Not applicable (no figures stated)" };
  function section(title, body) { return el("section", { "class": "block" }, el("h3", {}, title), body); }
  function lines(list, none) {
    return list.length ? el("ul", { "class": "points" }, list.map(function (text) { return el("li", {}, text); }))
      : el("p", { "class": "quiet" }, none);
  }
  function stepItem(step) {
    var kind = STEP[step.status] || [D.words(step.status), "·", "ran"];
    var read = Object.keys(step.rows_read).map(function (table) {  // "delivery_report" and 2 -> "2 delivery reports"
      return D.plural(step.rows_read[table], D.words(table).replace(/s$/, ""));
    });
    return el("li", { "class": "step " + kind[2] }, el("span", { "class": "tick", "aria-hidden": "true" }, kind[1]),
      el("div", {}, el("p", { "class": "step-name" }, D.words(step.name), el("span", {}, kind[0])),
        el("p", { "class": "quiet" }, step.purpose),
        step.args ? el("p", { "class": "quiet mono" }, step.args) : null,
        el("p", { "class": "quiet" }, (read.length ? "Read " + read.join(", ") : "Read no records") + " · " +
          count(step.duration_ms) + " ms"),
        step.detail ? el("p", { "class": "quiet" }, step.detail) : null));
  }
  function factItem(turn, fact) {
    var cited = {};
    turn.citations.forEach(function (c) { cited[c.id] = true; });
    var records = (fact.sources || []).map(function (id) {
      return cited[id] ? el("button", { type: "button", "class": "idlink", "data-key": "record-" + fact.id + "-" + id,
        onclick: function (event) { D.openSources(turn, { id: id, extra: workings(fact), opener: event.currentTarget }); } }, id)
        : el("span", { "class": "mono" }, id);
    });
    return el("li", {}, el("p", {}, el("span", { "class": "mono quiet" }, fact.id), " " + fact.label + ": ",
      el("b", {}, shownValue(fact)), said(fact) ? [" ", D.chip(said(fact), "wait")] : null),
    fact.formula ? el("p", { "class": "quiet" }, fact.formula) : null,
    records.length ? el("p", { "class": "records" }, records) : null);
  }
  function modelUse(turn) {
    var usage = turn.usage, models = usage.models || [];
    var rows = [["Mode", usage.mode === "replay" ? "Precomputed example" : D.sentence(usage.mode)],
      ["Model", models.map(function (m) { return D.modelName(m.model); }).join(", ") || "none called"],
      ["Calls", count(usage.calls)],
      ["Tokens", models.map(function (m) { return count(m.input_tokens) + " in, " + count(m.output_tokens) + " out"; }).join("; ") || "none"],
      ["Cost", isNumber(usage.cost_usd) ? D.usd(usage.cost_usd) : "unknown"],
      ["Prompts", turn.agent.prompt_versions.join(", ") || "none"],
      ["Number check", CHECKED[turn.agent.checked] || D.words(turn.agent.checked)]];
    return el("dl", {}, rows.map(function (r) { return [el("dt", {}, r[0]), el("dd", {}, r[1])]; }));
  }
  /* The button and the box it opens. `work` keeps which answers are open while the list is rebuilt. */
  D.howIGotThis = function (turn, key, work) {
    var id = "how-" + key + "-" + turn.turn_id, open = !!(work && work[turn.turn_id]), agent = turn.agent;
    var box = el("div", { id: id, "class": "how", hidden: !open },
      section("Understood as", lines(agent.understood, "No name had to be matched.")),
      section("Steps", agent.steps.length ? el("ol", { "class": "trail" }, agent.steps.map(stepItem))
        : el("p", { "class": "quiet" }, "No tool was needed.")),
      section("Data", turn.facts.length ? el("ul", { "class": "facts-list" },
        turn.facts.map(function (f) { return factItem(turn, f); })) : el("p", { "class": "quiet" }, "No figure was read.")),
      section("Rules applied", lines(agent.rules, "No rule changed what was read.")),
      section("Model use", modelUse(turn)));
    var button = el("button", { type: "button", "class": "showwork", "aria-expanded": String(open), "aria-controls": id,
      "data-key": "work" }, "How I got this");
    button.addEventListener("click", function () {
      box.hidden = !box.hidden;
      button.setAttribute("aria-expanded", String(!box.hidden));
      if (work) work[turn.turn_id] = !box.hidden;
    });
    return el("div", { "class": "how-wrap" }, button, box);
  };
})(Desk);
