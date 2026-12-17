/* Campaign Desk answers: one entry per turn, the clarification card, and the conversation beside its artifact panel.
   Shared by the live app and the public demo. */
(function (D) {
  var el = D.el, append = D.append, isNumber = D.isNumber, cents = D.cents, percent = D.percent;
  var STATUS = { clarify: ["Needs a choice", "wait"], reword: ["Needs your input", "wait"], no_match: ["No match", "hide"], partial: ["Partial answer", "wait"],
    unresolved: ["Not matched", "wait"], failed: ["Not answered", "fail"] };
  var FIELDS = { budget_cents: "Budget", as_of: "Evidence cutoff", deadline: "Decision deadline",
    secondary_limit_pct: "Limit", regions: "Places", ad_ids: "Ads", message: "Question", choice_id: "Choice",
    scenario_id: "Original request", parent_turn_id: "Earlier answer", mode: "Mode" };
  D.fieldName = function (key) { return FIELDS[key] || D.sentence(D.words(key)); };

  /* A turn with every list in place, so that no renderer has to ask whether a field came. */
  D.normalize = function (turn) {
    var t = {};
    Object.keys(turn).forEach(function (key) { t[key] = turn[key]; });
    ["choices", "rows", "ads", "facts", "citations", "checks", "stages", "delta", "warnings", "suggestions"]
      .forEach(function (key) { t[key] = t[key] || []; });
    t.errors = t.errors || {};
    t.usage = t.usage || { mode: "offline", calls: 0, cost_usd: null, models: [] };
    if (t.context) t.context.origins = t.context.origins || {};
    if (t.plan) t.plan.allocations = t.plan.allocations || [];
    t.rows.forEach(function (r) { r.sources = r.sources || []; });
    if (t.agent) {
      ["points", "options", "alternatives", "understood", "steps", "rules", "prompt_versions"]
        .forEach(function (key) { t.agent[key] = t.agent[key] || []; });
      t.agent.alternatives.forEach(function (a) {
        a.rows = a.rows || [];
        a.notes = a.notes || [];
        a.plan.allocations = a.plan.allocations || [];
        a.rows.concat(a.plan.allocations).forEach(function (x) { x.sources = x.sources || []; });
      });
      t.agent.steps.forEach(function (s) { s.rows_read = s.rows_read || {}; });
    }
    return t;
  };

  D.patchWords = function (patch) {
    var p = patch || {}, out = [];
    if (isNumber(p.budget_cents)) out.push("budget " + cents(p.budget_cents));
    if (p.as_of) out.push("evidence cutoff " + D.day(p.as_of, true));
    if (p.deadline) out.push("decision deadline " + D.day(p.deadline, true));
    if (isNumber(p.secondary_limit_pct)) out.push("limit " + percent(p.secondary_limit_pct));
    if (p.regions) out.push("only " + p.regions.join(", "));
    if (p.ad_ids) out.push("only " + p.ad_ids.join(", "));
    return out.join(", ");
  };
  function statusOf(turn) {  // an answer with nothing to choose from is not asking for a choice
    return STATUS[turn.status === "clarify" && !turn.choices.length ? "reword" : turn.status];
  }
  D.statusWords = function (turn) { var found = statusOf(turn); return found ? found[0] : ""; };
  D.turnTitle = function (turn) {
    return turn.title || D.statusWords(turn) || "Answer";
  };

  /* ---------- context line: client, scope, cutoff, objective and limit, and where each value came from ---------- */
  function contextLine(turn, onChange, changeOpen) {
    var c = turn.context;
    if (!c) return null;
    function tag(key, other) {
      var origin = c.origins[key] || (other && c.origins[other]);
      return origin === "user" ? el("em", {}, "you set") : origin === "derived" ? el("em", {}, "derived") : null;
    }
    var limit = c.limit_label && c.limit_label.indexOf("%") >= 0 ? c.limit_label
      : [c.limit_label || "Limit", isNumber(c.limit_pct) ? percent(c.limit_pct) : ""].filter(Boolean).join(" ");
    var items = [["Client", c.client, tag("client")], ["Scope", c.scope, tag("scope", "regions")],
      ["As of", c.as_of ? D.day(c.as_of, true) : "", tag("as_of")],
      ["Deadline", c.deadline ? D.day(c.deadline, true) : "", tag("deadline")],
      ["Objective", c.objective, tag("objective")],
      ["Limit", isNumber(c.limit_pct) || c.limit_label ? limit : "", tag("limit_pct", "secondary_limit_pct")],
      ["Budget", isNumber(c.budget_cents) ? cents(c.budget_cents) : "", tag("budget_cents")]];
    return el("div", { "class": "context" },
      el("dl", {}, items.filter(function (i) { return i[1]; }).map(function (i) {
        return el("div", {}, el("dt", {}, i[0]), el("dd", {}, i[1], i[2]));
      })),
      onChange ? el("button", { type: "button", "class": "btn light", "data-key": "change", "aria-expanded": String(!!changeOpen),
        onclick: onChange }, "Change") : null);
  }

  /* ---------- a choice the user must make ---------- */
  function choiceDetail(c) {
    return ["As of " + D.day(c.as_of, true), c.deadline ? "deadline " + D.day(c.deadline, true) : "",
      "budget " + cents(c.budget_cents), c.regions.join(", "), c.audience, c.objective,
      (c.ad_ids || []).length ? "ads " + c.ad_ids.join(", ") : ""].filter(Boolean).join(" · ");
  }
  var SHOWN = 3;
  function clarifyCard(turn, options) {
    var answered = options.answered, dismissed = options.dismissed;
    var locked = !!answered || !options.onChoose;
    var head = [el("p", { "class": "asked" }, turn.question), el("h3", {}, turn.title || "Which one did you mean?"),
      el("p", {}, turn.message)];
    if (dismissed) {
      return el("div", { "class": "card clarify" }, head, el("p", { "class": "quiet" }, "You left this question open."),
        el("button", { type: "button", "class": "btn light", "data-key": "reopen", onclick: options.onReopen }, "Reopen"));
    }
    var picked = options.picked || null;  // kept by the caller, so a rebuilt entry shows the same choice
    var submit = el("button", { type: "submit", "class": "btn primary", disabled: !picked, "data-key": "continue" }, "Continue");
    var name = "choice-" + turn.turn_id;
    var radios = turn.choices.map(function (c, i) {
      var input = el("input", { type: "radio", name: name, value: c.id, disabled: locked, "data-key": name + "-" + i,
        onchange: function () { picked = c.id; submit.disabled = false; if (options.onPick) options.onPick(c.id); } });
      input.checked = c.id === picked;
      return el("label", { "class": "radio" }, input, el("span", {}, el("b", {}, c.label), el("small", {}, choiceDetail(c))));
    });
    /* Three up front; the rest are one press away, so that look-alike decisions can all be picked. */
    var held = turn.expanded ? [] : radios.slice(SHOWN).filter(function (label) { return !label.firstChild.checked; });
    held.forEach(function (label) { label.hidden = true; });
    var showMore = held.length ? el("button", { type: "button", "class": "btn text", "data-key": "more", onclick: function () {
      turn.expanded = true;
      held.forEach(function (label) { label.hidden = false; });
      showMore.remove();
      held[0].firstChild.focus();
    } }, "Show " + held.length + " more") : null;
    return el("form", { "class": "card clarify", onsubmit: function (event) {
      event.preventDefault();
      if (picked && !locked) options.onChoose(picked);
    } }, head,
      el("fieldset", { "class": "choice-row" }, el("legend", {}, el("span", { "class": "icon-tile", "aria-hidden": "true" }, "◷"),
        el("span", { "class": "mono-label" }, "Decision snapshot")), radios, showMore),
      turn.more_choices ? el("p", { "class": "quiet" }, turn.more_choices + " more not shown. Name a date, a place or a budget to narrow it.") : null,
      answered ? el("p", { "class": "quiet" }, "Answered below.") : options.onChoose ? el("div", { "class": "card-foot" },
        el("button", { type: "button", "class": "btn text", "data-key": "cancel", onclick: options.onCancel }, "Cancel"), submit) : null);
  }

  /* ---------- one entry ---------- */
  D.userBubble = function (text) {
    return el("div", { "class": "bubble-row" }, el("p", { "class": "bubble" }, el("span", { "class": "sr-only" }, "You asked: "), text));
  };
  D.whenRule = function (parts) {
    return el("p", { "class": "when" }, el("span", {}, parts.filter(Boolean).join(" · ")));
  };
  function showWork(turn, key, options) {
    var id = "work-" + key + "-" + turn.turn_id, open = !!(options.work && options.work[turn.turn_id]);
    var box = el("div", { id: id, "class": "work", hidden: !open }, D.stepTrail(turn));
    var button = el("button", { type: "button", "class": "showwork", "aria-expanded": String(open), "aria-controls": id,
      "data-key": "work" }, "Show work");
    button.addEventListener("click", function () {
      box.hidden = !box.hidden;
      button.setAttribute("aria-expanded", String(!box.hidden));
      if (options.work) options.work[turn.turn_id] = !box.hidden;
    });
    return [button, box];
  }
  function lead(turn) {
    var ids = [];
    if (turn.plan) turn.plan.allocations.forEach(function (a) { ids = ids.concat(a.sources); });
    turn.facts.forEach(function (f) { if (f.group === "headline") ids = ids.concat(f.sources); });
    if (!ids.length) ids = turn.citations.map(function (c) { return c.id; });
    return ids.filter(function (id, i) { return ids.indexOf(id) === i; }).slice(0, 5);
  }
  /* options: number, when, branchOf, work, onChange, changeOpen, changeForm, onBranch, onSuggestion, onOpen, stale,
     clarification handlers, rating, onRate, onAgain, onShare, onExport and extra (nodes added at the end). A turn of
     the model agent has `agent`. */
  D.answerEntry = function (turn, options) {
    var key = "a" + options.number;
    var status = statusOf(turn);
    var heading = el("h2", { id: "h-" + turn.turn_id, tabindex: "-1", "data-key": "title" }, D.turnTitle(turn));
    var asked = turn.question || (turn.intent === "change" ? "Changed assumptions" : "Question " + options.number);
    var errors = Object.keys(turn.errors);
    var agent = turn.agent, asking = !!agent && turn.status === "clarify" && agent.options.length > 0;
    /* "No match" adds nothing under a title that already says why the desk could not take the question. */
    var chip = turn.status === "no_match" && turn.intent === "unsupported" ? null : status;
    var body;
    if (asking) {
      body = [heading, D.alternativeCards(turn), D.askCard(turn, options)];
      heading.className = "sr-only";
    } else if (turn.status === "clarify" && turn.choices.length) {
      body = [heading, clarifyCard(turn, options), turn.ads.length ? D.adGallery(turn, turn.ads) : null];
      heading.className = "sr-only";
    } else {
      body = [heading,
        chip && turn.title ? el("p", {}, D.chip(chip[0], chip[1])) : null,  // without a title the heading says it
        agent ? el("p", { "class": "say" }, D.factMarks(turn, turn.message))
          : el("p", { "class": "say" }, turn.message, " ", D.cites(turn, lead(turn))),
        agent && agent.points.length ? el("ul", { "class": "points" }, agent.points.map(function (point) {
          return el("li", {}, D.factMarks(turn, point));
        })) : null,
        agent ? D.picture(agent.visual) : null,
        errors.length ? el("ul", { "class": "errors" }, errors.map(function (field) {
          return el("li", {}, el("b", {}, D.fieldName(field) + ": "), turn.errors[field]);
        })) : null,
        contextLine(turn, options.onChange, options.changeOpen),
        options.changeOpen && options.changeForm ? options.changeForm(turn) : null,
        turn.warnings.length ? el("ul", { "class": "warnings" }, turn.warnings.map(function (w) {
          return el("li", {}, el("b", {}, "Note: "), w);
        })) : null,
        D.deltaBlock(turn, key),
        D.hasArtifact(turn) && options.onOpen ? D.artifactCard(turn, options.onOpen) : null,
        el("div", { "class": "panel-slot", "data-slot": turn.turn_id })];
    }
    var actions = D.answerActions({
      copy: turn.status !== "clarify" || (agent && agent.alternatives.length) ? function () { return D.summaryText(turn); } : null,
      rating: options.rating, onRate: options.onRate, onAgain: options.onAgain, onShare: options.onShare,
      onExport: options.onExport, onBranch: turn.status !== "failed" ? options.onBranch : null
    });
    /* The one place that opens the records an answer cites. */
    var cited = turn.citations.length ? [el("button", { type: "button", "class": "source-link", "data-key": "sources",
      onclick: function (event) { D.openSources(turn, { opener: event.currentTarget }); } },
      D.plural(turn.citations.length, "source")), " · "] : null;
    return el("article", { "class": "entry", id: "turn-" + turn.turn_id, "aria-labelledby": "h-" + turn.turn_id, "data-turn": turn.turn_id },
      D.userBubble(asked),
      D.whenRule(["Answer " + options.number, options.when, turn.usage.mode === "replay" ? "Precomputed example" : D.sentence(turn.usage.mode),
        options.branchOf ? "branch of answer " + options.branchOf : ""]),
      options.stale ? el("p", { "class": "banner wait" }, "Computed from an earlier version of the data. Ask again to refresh it.") : null,
      agent ? null : showWork(turn, key, options),
      body,
      agent ? D.howIGotThis(turn, key, options.work) : null,
      turn.status !== "clarify" || agent ? el("p", { "class": "quiet took" }, cited, D.usageWords(turn.usage)) : null,
      actions,
      options.onSuggestion && turn.suggestions.length ? el("ul", { "class": "chips", "aria-label": "Next questions" },
        turn.suggestions.map(function (s, i) {
          return el("li", {}, el("button", { type: "button", "class": "suggest", "data-key": "suggest-" + i,
            onclick: function () { options.onSuggestion(s); } }, s.label));
        })) : null,
      options.extra || null);
  };

  /* ---------- what this conversation made, read and cost ---------- */
  D.usd = function (v) { return v === 0 ? "$0.00" : D.money(v, v < 1 ? 4 : 2); };
  D.modelName = function (id) {  // "openai/gpt-6-luna" -> "GPT-6 Luna"
    return String(id).replace(/^.*\//, "").split("-").reduce(function (name, part) {
      if (!name) return part === "gpt" ? "GPT" : D.sentence(part);
      return name + (name === "GPT" ? "-" + part : " " + D.sentence(part));
    }, "");
  };
  /* Adds up the turns. A turn whose cost is unknown still counts what is known and marks the total as incomplete. */
  D.chatUsage = function (turns) {
    var found = {}, order = [], out = { total: 0, unknown: false, live: false, replay: false };
    turns.forEach(function (turn) {
      var usage = turn.usage, models = usage.models || [];
      if (usage.mode === "live") out.live = true;
      if (usage.mode === "replay") out.replay = true;
      if (D.isNumber(usage.cost_usd)) out.total += usage.cost_usd;
      else {
        out.unknown = true;
        models.forEach(function (m) { if (D.isNumber(m.cost_usd)) out.total += m.cost_usd; });
      }
      models.forEach(function (m) {
        var sum = found[m.model];
        if (!sum) {
          sum = found[m.model] = { model: m.model, input_tokens: 0, output_tokens: 0, cost_usd: 0 };
          order.push(m.model);
        }
        sum.input_tokens += m.input_tokens;
        sum.output_tokens += m.output_tokens;
        sum.cost_usd = sum.cost_usd === null || !D.isNumber(m.cost_usd) ? null : sum.cost_usd + m.cost_usd;
      });
    });
    out.models = order.map(function (id) { return found[id]; });
    return out;
  };
  function marks(kinds) {
    return el("span", { "class": "marks", "aria-hidden": "true" }, kinds.slice(0, 4).map(function (kind) {
      return el("i", { title: D.words(kind) }, String(kind).charAt(0).toUpperCase());
    }));
  }
  /* options: open (usage rows shown), onUsage, onOutput. */
  D.chatCard = function (turns, options) {
    var made = turns.filter(D.hasArtifact), sources = [], seen = {}, kinds = [];
    turns.forEach(function (turn) {
      turn.citations.forEach(function (c) {
        if (seen[c.id]) return;
        seen[c.id] = true;
        sources.push(c);
        if (kinds.indexOf(c.kind) < 0) kinds.push(c.kind);
      });
    });
    var spent = D.chatUsage(turns);
    var total = D.usd(spent.total) + (spent.unknown ? " + unknown" : "");
    function row(key, label, detail, count, onClick) {
      return el("button", { type: "button", "class": "chat-row", "data-key": "chat-" + key, disabled: !count, onclick: onClick },
        el("span", {}, label), el("span", { "class": "chat-end" }, detail, el("b", {}, D.count(count)),
          el("span", { "aria-hidden": "true" }, "\u203a")));
    }
    var usage = el("details", { "class": "chat-usage", open: options.open ? "open" : null },
      el("summary", { "data-key": "chat-usage", onclick: function () { options.onUsage(!usage.open); } },
        el("span", {}, "Usage"), el("b", {}, total)),
      el("dl", {}, spent.models.map(function (m) {
        return [el("dt", {}, D.modelName(m.model),
          el("small", {}, D.count(m.input_tokens) + " tokens in \u00b7 " + D.count(m.output_tokens) + " out")),
        el("dd", {}, D.isNumber(m.cost_usd) ? D.usd(m.cost_usd) : "unknown")];
      }), el("dt", { "class": "total" }, "Total for this chat"), el("dd", { "class": "total" }, total)),
      spent.live ? null : el("p", { "class": "quiet" }, spent.replay ? "Precomputed example: no model was called."
        : "Offline: no model was called, so nothing was charged."),
      document.querySelector('a[href="#/cost"]')
        ? el("p", {}, el("a", { href: "#/cost", "data-key": "chat-cost" }, "View the cost of the saved planning run")) : null);
    return el("section", { "class": "chat-card", "aria-label": "This chat" },
      row("outputs", "Outputs", null, made.length, function () { options.onOutput(made[made.length - 1].turn_id); }),
      row("sources", "Sources", marks(kinds), sources.length, function (event) {
        D.openSources({ citations: sources }, { opener: event.currentTarget });
      }),
      usage);
  };

  /* ---------- the conversation and, beside it on wide screens or under the answer on narrow ones, the panel ---------- */
  D.stage = function (findTurn, allTurns) {
    var list = el("div", { "class": "turns" });
    var aside = el("aside", { "class": "side" });
    var below = el("div", { "class": "chat-below" });  // where the card goes when there is no room beside
    var column = el("div", { "class": "column" }, list, below);
    var root = el("div", { "class": "stage" }, column, aside);
    var wide = window.matchMedia("(min-width: 1101px)");
    var state = { open: null, tab: "summary", usageOpen: null };
    function place() {
      var held = document.activeElement, key = held && held.closest && held.closest(".chat-card") &&
        held.getAttribute("data-key");
      root.querySelectorAll(".panel, .chat-card").forEach(function (old) { old.remove(); });
      var turn = state.open ? findTurn(state.open) : null;
      var beside = !!turn && wide.matches;
      var turns = allTurns();
      /* Open until the person says otherwise, but folded while an artifact needs the height. */
      var card = turns.length ? D.chatCard(turns, { open: state.usageOpen === null ? !beside && wide.matches : state.usageOpen,
        onUsage: function (isOpen) { state.usageOpen = isOpen; }, onOutput: function (id) { open(id); } }) : null;
      if (card) (wide.matches ? aside : below).appendChild(card);
      root.classList.toggle("split", beside);
      /* The card's column is kept from the first question on, so nothing jumps when its answer arrives. */
      root.classList.toggle("with-card", wide.matches && !beside && list.children.length > 0);
      /* There is more than one conversation view; only the one on the page may widen it. */
      if (root.isConnected) document.getElementById("app").classList.toggle("wide", beside);
      if (key) {
        var again = root.querySelector('.chat-card [data-key="' + key + '"]');
        if (again) again.focus({ preventScroll: true });
      }
      list.querySelectorAll("[data-card]").forEach(function (card) {
        card.setAttribute("aria-expanded", String(!!turn && card.getAttribute("data-card") === state.open));
      });
      if (!turn) return;
      var panel = D.artifactPanel(turn, { tab: state.tab, onTab: function (key) { state.tab = key; }, onClose: close });
      if (beside) aside.appendChild(panel);
      else {
        var slot = list.querySelector('[data-slot="' + CSS.escape(state.open) + '"]');
        if (slot) slot.appendChild(panel);
      }
    }
    /* Opens the panel without moving the keyboard: for an answer that has just arrived. */
    function show(id) {
      if (state.open !== id) state.tab = "summary";
      state.open = id;
      place();
    }
    function open(id) {
      show(id);
      var title = root.querySelector(".panel h2");
      if (!title) return;
      title.focus({ preventScroll: true });
      /* Beside the conversation the panel is usually in view already; scroll only when it is not. */
      var top = title.getBoundingClientRect().top;
      if (!wide.matches || top < 0 || top > window.innerHeight - 80) title.closest(".panel").scrollIntoView({ block: "start" });
    }
    function close() {
      var id = state.open;
      state.open = null;
      place();
      var card = id && list.querySelector('[data-card="' + CSS.escape(id) + '"]');
      if (card) card.focus();
    }
    root.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && event.target.closest && event.target.closest(".panel") && !event.defaultPrevented) close();
    });
    wide.addEventListener("change", place);
    return { root: root, list: list, column: column, state: state, place: place, show: show, open: open, close: close,
      isWide: function () { return wide.matches; } };
  };

  /* Rebuilds part of the page without losing the keyboard's place. */
  D.keepingFocus = function (container, rebuild) {
    var active = document.activeElement, key = null, turn = null;
    if (active && container.contains(active) && active.getAttribute("data-key")) {
      key = active.getAttribute("data-key");
      var entry = active.closest("[data-turn]");
      turn = entry && entry.getAttribute("data-turn");
    }
    rebuild();
    if (!key) return;
    var within = turn ? container.querySelector('[data-turn="' + CSS.escape(turn) + '"]') : container;
    var again = within && within.querySelector('[data-key="' + CSS.escape(key) + '"]');
    if (again) again.focus({ preventScroll: true });
  };
})(Desk);
