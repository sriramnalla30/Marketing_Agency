/* Campaign Desk, live: Ask, Explore, Saved and the original requests.
   Present only when serve_ui.py serves the page, and it talks only to that server. */
(function (D) {
  var el = D.el, append = D.append, isNumber = D.isNumber;
  var LIVE = D.block("live");
  if (!LIVE) return;
  var CAN_GO_LIVE = (LIVE.modes || []).indexOf("live") >= 0;
  var LIMIT = 2000;

  function times() {
    try { return JSON.parse(D.recall("desk-times")) || {}; } catch (e) { return {}; }
  }
  var S = {
    threadId: D.recall("desk-thread"), turns: [], times: times(), restoring: false, restoreError: "",
    ratings: {}, asked: {},  // by answer: the user's thumb, and what was asked for it
    explore: { state: "idle" }, saved: { state: "idle" }, requests: { state: "idle" }, mode: CAN_GO_LIVE ? "live" : "offline",
    busy: false, pending: null, failure: null, controller: null,
    replyTo: null,  // null: follow the latest answer; "": a new topic; else the answer to branch from
    heldPatch: null, change: null, work: {}, picks: {}, dismissed: {}, focusTurn: null,
    exploreSearch: "", requestSearch: "", screen: null
  };
  var view = { app: null, screen: null };

  /* ---------- talking to the desk ---------- */
  function failure(message, status) {
    var error = new Error(message);
    error.status = status;
    return error;
  }
  function api(method, path, body, signal) {
    var headers = { "X-Desk-Token": LIVE.token };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    return fetch(path, { method: method, headers: headers, signal: signal, cache: "no-store",
      body: body === undefined ? undefined : JSON.stringify(body) })
      .then(function (reply) {
        return reply.text().then(function (text) {
          var data = null;
          try { data = JSON.parse(text); } catch (e) { data = null; }
          if (!reply.ok) throw failure((data && data.error) || "the desk replied " + reply.status, reply.status);
          if (!data) throw failure("the desk sent a reply that could not be read", reply.status);
          return data;
        });
      }, function (problem) {
        if (problem.name === "AbortError") throw problem;
        throw failure("The local desk is not answering. Check that serve_ui.py is still running.", 0);
      });
  }
  function threadPath(id) { return "/api/v1/threads/" + encodeURIComponent(id); }
  D.api = api;  // the Evaluator screen reads the saved sessions through the same checked door
  function setThread(id) {
    S.threadId = id;
    D.keep("desk-thread", id);
    return id;
  }
  function restore() {
    if (!S.threadId || S.restoring || S.busy) return;
    S.restoring = true;
    api("GET", threadPath(S.threadId)).then(function (body) {
      S.turns = (body.turns || []).map(D.normalize);
      S.ratings = body.ratings || {};
      S.asked = body.asked || {};
      S.restoreError = "";
      var last = S.turns[S.turns.length - 1];
      if (last && stage.isWide() && D.opensItself(last) && !S.focusTurn) stage.state.open = last.turn_id;
    }).catch(function (problem) {
      if (problem.status === 404) setThread(null);
      else S.restoreError = "The earlier conversation could not be read: " + problem.message;
    }).then(function () {
      S.restoring = false;
      refresh();
    });
  }
  function load(key, path) {
    if (S[key].state === "loading" || S[key].state === "ok") return;
    S[key] = { state: "loading" };
    api("GET", path).then(function (body) { S[key] = { state: "ok", data: body }; },
      function (problem) { S[key] = { state: "error", message: problem.message, status: problem.status }; })
      .then(refresh);
  }
  function loadExplore() { load("explore", "/api/v1/explore"); }
  function loadRequests() { load("requests", "/api/v1/requests"); }
  function retryBox(key, loader) {
    return el("div", { "class": "banner fail" }, el("p", {}, el("b", {}, "Not loaded. "), S[key].message),
      el("button", { type: "button", "class": "btn light", onclick: function () {
        S[key] = { state: "idle" };
        loader();
        refresh();
      } }, "Try again"));
  }

  /* ---------- sending ---------- */
  function cleanPatch(patch) {
    var out = {};
    Object.keys(patch || {}).forEach(function (key) {
      if (patch[key] !== null && patch[key] !== undefined) out[key] = patch[key];
    });
    return out;
  }
  function sameAsk(a, b) {
    return ["message", "parent_turn_id", "choice_id", "scenario_id", "patch"].every(function (key) {
      return JSON.stringify(a[key] || null) === JSON.stringify(b[key] || null);
    }) && a.mode === S.mode;
  }
  function askedWords(input) {
    if (input.message) return input.message;
    if (input.choice_id) {
      var label = "";
      S.turns.forEach(function (t) {
        t.choices.concat(t.agent ? t.agent.options : []).forEach(function (c) {
          if (c.id === input.choice_id) label = c.label;
        });
      });
      return label || "A choice";
    }
    return "Change: " + D.patchWords(input.patch);
  }
  function indexOf(turnId) {
    for (var i = 0; i < S.turns.length; i++) if (S.turns[i].turn_id === turnId) return i;
    return -1;
  }
  /* The answer a follow-up continues from: the latest one that was not a refusal or a question left open. */
  function tip() {
    for (var i = S.turns.length - 1; i >= 0; i--) {
      var turn = S.turns[i];
      if (turn.status === "failed") continue;
      return S.dismissed[turn.turn_id] ? turn.parent_turn_id || null : turn.turn_id;
    }
    return null;
  }
  function accept(turn, input) {
    var t = D.normalize(turn), at = indexOf(t.turn_id);
    if (at >= 0) S.turns[at] = t;
    else S.turns.push(t);
    S.asked[t.turn_id] = Object.keys(input).reduce(function (kept, key) {
      if (key !== "client_request_id" && key !== "mode") kept[key] = input[key];
      return kept;
    }, {});
    S.times[t.turn_id] = new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    D.keep("desk-times", JSON.stringify(S.times));
    S.replyTo = null;
    S.heldPatch = null;
    if (t.status === "failed") {
      if (input.message && !box.value) setDraft(input.message);
    } else {
      S.change = null;
    }
    if (stage.isWide()) stage.state.open = D.opensItself(t) ? t.turn_id : null;
    else stage.state.open = null;
    stage.state.tab = "summary";
    return t;
  }
  function send(input, retried) {
    if (S.busy) return;
    var prior = S.failure && S.failure.input;
    var full = { client_request_id: prior && sameAsk(prior, input) ? prior.client_request_id : D.newId(), mode: S.mode };
    Object.keys(input).forEach(function (key) {
      if (key !== "client_request_id" && key !== "mode" && input[key] !== null && input[key] !== undefined) full[key] = input[key];
    });
    S.busy = true;
    S.failure = null;
    S.pending = { input: full, words: askedWords(full), step: S.threadId ? 1 : 0, steps: [] };
    S.controller = new AbortController();
    var signal = S.controller.signal, arrived = null, unwatch = null;
    if (full.message && box.value.trim() === full.message) setDraft("");
    refresh();
    scrollToNode(stage.list.lastElementChild);
    D.announce("Sending your question.");
    var opened = S.threadId ? Promise.resolve(S.threadId)
      : api("POST", "/api/v1/threads", {}, signal).then(function (body) { return setThread(body.thread_id); });
    opened.then(function (id) {
      S.pending.step = 1;
      refresh();
      D.announce("Waiting for the desk to answer.");
      if (full.mode === "live") unwatch = watch(id, full.client_request_id);
      return api("POST", threadPath(id) + "/turns", full, signal);
    }).then(function (turn) {
      arrived = accept(turn, full);
    }).catch(function (problem) {
      var stopped = problem.name === "AbortError";
      if (problem.status === 404 && !full.parent_turn_id && !retried) {
        setThread(null);  // the desk no longer knows this conversation and nothing depends on it: open another
        S.retry = input;
        return;
      }
      S.failure = { input: full, words: S.pending.words, status: problem.status, stopped: stopped,
        message: stopped ? "You stopped waiting. The desk may still finish it; asking the same again returns that answer."
          : problem.status === 404 ? "The desk no longer knows this conversation. Start a new one."
            : problem.message };
      if (full.message && !box.value) setDraft(full.message);
    }).then(function () {
      if (unwatch) unwatch();
      S.busy = false;
      S.pending = null;
      S.controller = null;
      var again = S.retry;
      S.retry = null;
      if (again) return send(again, true);
      refresh();
      if (arrived) reveal(arrived.turn_id);
      else if (S.failure) {
        D.announce("Not answered. " + S.failure.message);
        /* "Stop waiting" and "Try again" are gone once pressed: hand the keyboard back to the question. */
        if (view.screen === "ask" && (document.activeElement === document.body || !document.activeElement)) box.focus();
      }
    });
  }
  /* While the model works, asks the desk which step it is on. Returns a function that stops asking. */
  function watch(threadId, requestId) {
    var over = false, timer = null;
    function look() {
      api("GET", threadPath(threadId) + "/progress?request=" + encodeURIComponent(requestId)).then(function (body) {
        var steps = body.steps || [];
        if (over || !S.pending || steps.length <= S.pending.steps.length) return;
        S.pending.steps = steps;
        var trail = stage.list.querySelector(".entry.pending .trail");
        if (trail) trail.replaceWith(pendingTrail());
        D.announce(steps[steps.length - 1]);
      }, function () { /* not started yet, or already over: there is nothing to show */ }).then(function () {
        if (!over) timer = setTimeout(look, 700);
      });
    }
    timer = setTimeout(look, 400);
    return function () {
      over = true;
      clearTimeout(timer);
    };
  }
  /* Shows a turn: the keyboard goes to it unless the user is typing the next question. */
  function reveal(turnId) {
    var node = document.getElementById("turn-" + turnId);
    var turn = S.turns[indexOf(turnId)];
    if (!turn) return;
    /* The title and the first sentence: the rest is on the page, not read out in one go. */
    var message = D.plain(turn.message);
    var title = D.turnTitle(turn), first = message.match(/^[\s\S]*?[.?!](?=\s|$)/);
    var choosing = turn.status === "clarify" && (turn.choices.length || (turn.agent && turn.agent.options.length));
    D.announce("Answer ready: " + title + (/[.?!]$/.test(title) ? " " : ". ") + (first ? first[0] : message) +
      (choosing ? " Choose an option above the question box." : ""));
    if (!node) return;
    var active = document.activeElement;
    /* A chip or button pressed in an earlier answer is left behind by the scroll, so the keyboard comes along. */
    if (active === document.body || active === null || active === view.app || stage.list.contains(active)) {
      node.querySelector("h2").focus({ preventScroll: true });
    }
    scrollToNode(node);
  }
  function scrollToNode(node) {
    if (node && view.screen === "ask") node.scrollIntoView({ block: "start" });
  }

  /* ---------- the composer: one text box, on the first screen and then under the conversation ---------- */
  var box = el("textarea", { id: "ask-box", rows: "1", maxlength: String(LIMIT), "data-key": "box" });
  var sendButton = el("button", { type: "submit", "class": "send", "aria-label": "Send", "data-key": "send" }, "↑");
  var contextRow = el("div", { "class": "composer-context" });
  var composer = el("form", { "class": "composer", onsubmit: function (event) { event.preventDefault(); submit(); } },
    el("label", { "class": "sr-only", "for": "ask-box" }, "Your question"), contextRow,
    el("div", { "class": "composer-pill" }, box, sendButton));
  function grow() {
    box.style.height = "auto";
    if (box.scrollHeight) box.style.height = Math.min(box.scrollHeight, 200) + "px";
  }
  function setDraft(text) {
    box.value = text;
    grow();
  }
  box.addEventListener("input", grow);
  box.addEventListener("keydown", function (event) {
    if (event.key !== "Enter" || event.isComposing) return;
    if (event.shiftKey && !(event.ctrlKey || event.metaKey)) return;
    event.preventDefault();
    if (!event.repeat) submit();
  });
  function submit() {
    var text = box.value.trim();
    if (!text) {
      D.announce("Write a question first.");
      box.focus();
      return;
    }
    if (S.busy) {
      D.announce("Still waiting for the last answer.");
      return;
    }
    send({ message: text, parent_turn_id: S.replyTo === null ? tip() : S.replyTo || null, patch: S.heldPatch });
  }
  function fill(text, replyTo, patch) {
    setDraft(text.slice(0, LIMIT));
    S.replyTo = replyTo;
    S.heldPatch = patch || null;
    drawComposer();
    box.focus();
    D.announce("Filled in. Press Send to ask it.");
  }
  function drawComposer() {
    var empty = !S.turns.length && !S.pending && !S.failure;
    box.setAttribute("placeholder", empty ? "Ask about a campaign, an ad or a budget" : "Ask a follow-up");
    sendButton.disabled = S.busy;
    D.keepingFocus(composer, function () {
      contextRow.textContent = "";
      var following = S.replyTo ? "Following up on answer " + (indexOf(S.replyTo) + 1)
        : S.replyTo === "" && S.turns.length ? "A new topic: nothing is carried over" : "";
      if (following) {
        append(contextRow, el("span", { "class": "reply" }, following, el("button", { type: "button", "class": "btn text",
          "data-key": "unreply", onclick: function () { S.replyTo = null; drawComposer(); box.focus(); } }, "Follow the latest instead")));
      }
      if (S.heldPatch) {
        append(contextRow, el("span", { "class": "reply" }, "With " + D.patchWords(S.heldPatch), el("button", { type: "button",
          "class": "btn text", "data-key": "unpatch", onclick: function () { S.heldPatch = null; drawComposer(); box.focus(); } },
          "Remove")));
      }
    });
  }

  /* ---------- "Change": budget, cutoff, deadline and limit, previewed before they are sent ---------- */
  function initialValues(context) {
    return { budget: isNumber(context.budget_cents) ? String(context.budget_cents / 100) : "", as_of: context.as_of || "",
      deadline: context.deadline || "", limit: isNumber(context.limit_pct) ? String(context.limit_pct) : "" };
  }
  function changeSet(context, values) {
    var before = initialValues(context), patch = {}, lines = [], problems = [];
    function changed(key) { return values[key] !== "" && values[key] !== before[key]; }
    function amount(key, top, name) {
      var number = Number(values[key]);
      if (!isFinite(number) || number < 0 || number > top) {
        problems.push(name + " must be a number from 0 to " + D.count(top));
        return null;
      }
      return number;
    }
    if (changed("budget")) {
      var budget = amount("budget", 1000000, "Budget");
      if (budget !== null) {
        patch.budget_cents = Math.round(budget * 100);
        lines.push(["Budget", before.budget === "" ? "not set" : D.money(Number(before.budget)), D.money(patch.budget_cents / 100)]);
      }
    }
    [["as_of", "as_of", "Evidence cutoff"], ["deadline", "deadline", "Decision deadline"]].forEach(function (f) {
      if (!changed(f[0])) return;
      patch[f[1]] = values[f[0]];
      lines.push([f[2], before[f[0]] ? D.day(before[f[0]], true) : "not set", D.day(values[f[0]], true)]);
    });
    if (changed("limit")) {
      var limit = amount("limit", 100, "Limit");
      if (limit !== null) {
        patch.secondary_limit_pct = limit;
        lines.push(["Limit", before.limit === "" ? "not set" : before.limit + "%", D.percent(limit)]);
      }
    }
    return { patch: patch, lines: lines, problems: problems };
  }
  function changeForm(turn) {
    var values = S.change.values;
    var preview = el("div", { "class": "preview" });
    var submitChange = el("button", { type: "submit", "class": "btn primary", "data-key": "send-change" }, "Send change");
    function draw() {
      var set = changeSet(turn.context, values);
      preview.textContent = "";
      append(preview, [set.problems.map(function (p) { return el("p", { "class": "problem" }, el("b", {}, "Check: "), p); }),
        set.lines.length ? [el("p", { "class": "mono-label" }, "This will change"), el("ul", {}, set.lines.map(function (l) {
          return el("li", {}, el("b", {}, l[0] + ": "), l[1] + " → " + l[2]);
        }))] : el("p", { "class": "quiet" }, "Change a value to see what would be sent."),
        el("p", { "class": "quiet" }, S.mode === "live" ? "Live: sending this calls a paid model."
          : "Offline: no model calls. The earlier answer stays as it is.")]);
      submitChange.disabled = S.busy || !set.lines.length || set.problems.length > 0;
    }
    function field(key, label, type) {
      var input = el("input", { type: type, "data-key": "change-" + key, step: type === "number" ? "any" : null,
        min: type === "number" ? "0" : null });
      input.value = values[key];
      input.addEventListener("input", function () { values[key] = input.value; draw(); });
      return el("label", {}, label, input);
    }
    draw();
    return el("form", { "class": "card change", "aria-label": "Change assumptions", novalidate: true, onsubmit: function (event) {
      event.preventDefault();
      var set = changeSet(turn.context, values);
      if (set.lines.length && !set.problems.length) send({ parent_turn_id: turn.turn_id, patch: set.patch });
    } }, el("div", { "class": "fields" }, field("budget", "Budget (USD)", "number"), field("as_of", "Evidence cutoff", "date"),
      field("deadline", "Decision deadline", "date"), field("limit", (turn.context.limit_label || "Limit") + " (%)", "number")),
      preview, el("div", { "class": "card-foot" }, el("button", { type: "button", "class": "btn text", "data-key": "cancel-change",
        onclick: function () { toggleChange(turn); } }, "Cancel"), submitChange));
  }
  function toggleChange(turn) {
    var open = S.change && S.change.turnId === turn.turn_id;
    S.change = open ? null : { turnId: turn.turn_id, values: initialValues(turn.context) };
    drawList();
    var target = document.querySelector('#turn-' + CSS.escape(turn.turn_id) + (open ? ' [data-key="change"]' : ' [data-key="change-budget"]'));
    if (target) target.focus();
  }

  /* ---------- Ask ---------- */
  var stage = D.stage(function (id) { return S.turns[indexOf(id)]; }, function () { return S.turns; });
  function suggestion(turn, s) {
    var patch = cleanPatch(s.patch);
    var input = { parent_turn_id: turn.turn_id, message: s.message, patch: Object.keys(patch).length ? patch : null };
    if (S.mode === "live") fill(s.message || "", turn.turn_id, input.patch);  // never spend without a press of Send
    else send(input);
  }
  function rate(turnId, rating) {
    var before = S.ratings[turnId] || null;
    function show(value) {
      if (value) S.ratings[turnId] = value;
      else delete S.ratings[turnId];
      drawList();
    }
    show(rating);
    api("POST", threadPath(S.threadId) + "/feedback", { turn_id: turnId, rating: rating }).then(function () {
      D.announce(rating ? "Rating saved." : "Rating removed.");
    }).catch(function (problem) {
      show(before);
      D.announce("The rating was not saved. " + problem.message);
    });
  }
  function shareChat() { return D.copy(D.chatText(S.turns)); }
  function exportChat(kind) {
    var name = "campaign-desk-chat-" + new Date().toISOString().slice(0, 10) + "." + kind;
    if (kind === "md") D.download(name, "text/markdown", D.chatMarkdown(S.turns));
    else D.download(name, "application/json", JSON.stringify({ turns: S.turns, ratings: S.ratings }, null, 2));
    D.announce("Saved " + name + ".");
  }
  function entry(turn, i) {
    var parent = turn.parent_turn_id ? indexOf(turn.parent_turn_id) : -1;
    var latest = S.turns[S.turns.length - 1];
    return D.answerEntry(turn, {
      number: i + 1, when: S.times[turn.turn_id], branchOf: parent >= 0 && parent !== i - 1 ? parent + 1 : null, work: S.work,
      stale: !!(turn.data_version && latest.data_version && turn.data_version !== latest.data_version),
      onOpen: stage.open,
      rating: S.ratings[turn.turn_id],
      onRate: function (rating) { rate(turn.turn_id, rating); },
      onAgain: S.asked[turn.turn_id] ? function () { send(S.asked[turn.turn_id]); } : null,
      onShare: shareChat, onExport: exportChat,
      onBranch: function () {
        S.replyTo = turn.turn_id;
        drawComposer();
        box.focus();
        D.announce("The next question will follow answer " + (i + 1) + ".");
      },
      /* The controls need a decision to change: an agent answer about a whole campaign has none. */
      onChange: turn.context && (!turn.agent || isNumber(turn.context.budget_cents))
        ? function () { toggleChange(turn); } : null,
      changeOpen: !!(S.change && S.change.turnId === turn.turn_id), changeForm: changeForm,
      onSuggestion: function (s) { suggestion(turn, s); },
      answered: S.turns.some(function (t) { return t.parent_turn_id === turn.turn_id && t.status !== "failed"; }),
      picked: S.picks[turn.turn_id], dismissed: !!S.dismissed[turn.turn_id],
      onPick: function (id) { S.picks[turn.turn_id] = id; },
      onChoose: function (id) {
        S.picks[turn.turn_id] = id;
        send({ parent_turn_id: turn.turn_id, choice_id: id });
      },
      onElse: function () {
        S.replyTo = turn.turn_id;
        drawComposer();
        box.focus();
        D.announce("Write what you meant.");
      },
      onCancel: function () {
        S.dismissed[turn.turn_id] = true;
        drawList();
        box.focus();
        D.announce("The question is left open.");
      },
      onReopen: function () {
        delete S.dismissed[turn.turn_id];
        drawList();
        var radio = document.querySelector("#turn-" + CSS.escape(turn.turn_id) + ' input[type="radio"]');
        if (radio) radio.focus();
      }
    });
  }
  function step(state, name, detail) {
    var tick = state === "done" ? "✓" : "";
    return el("li", { "class": "step " + state }, el("span", { "class": "tick", "aria-hidden": "true" }, tick),
      el("div", {}, el("p", { "class": "step-name" }, name, el("span", {}, state === "done" ? "Done" : state === "now" ? "Now" : "Next")),
        detail ? el("p", { "class": "quiet" }, detail) : null));
  }
  function pendingTrail() {
    var waiting = S.pending.step === 1, live = S.pending.input.mode === "live", steps = S.pending.steps;
    if (steps.length) {
      return el("ol", { "class": "trail live" }, steps.map(function (name, i) {
        return step(i < steps.length - 1 ? "done" : "now", name);
      }));
    }
    return el("ol", { "class": "trail" }, step(waiting ? "done" : "now", "Open a conversation"),
      step(waiting ? "now" : "todo", "Wait for the desk's answer", live
        ? "A paid model may be called." : "Worked out on this computer, with no model call."));
  }
  function pendingEntry() {
    return el("article", { "class": "entry pending", "aria-label": "Waiting for the answer" }, D.userBubble(S.pending.words),
      D.whenRule(["Working", S.pending.input.mode === "live" ? "Live" : "Offline"]), pendingTrail(),
      el("button", { type: "button", "class": "btn light", "data-key": "stop", onclick: function () {
        if (S.controller) S.controller.abort();
      } }, "Stop waiting"));
  }
  function failureEntry() {
    var f = S.failure;
    return el("article", { "class": "entry", "aria-label": "Not answered" }, D.userBubble(f.words),
      el("div", { "class": "banner fail" }, el("p", {}, el("b", {}, "Not answered. "), f.message)),
      el("div", { "class": "tools" },
        f.status === 403 ? el("button", { type: "button", "class": "btn primary", onclick: function () { window.location.reload(); } },
          "Reload the page")
          : f.status === 404 ? el("button", { type: "button", "class": "btn primary", onclick: newConversation }, "New conversation")
            : el("button", { type: "button", "class": "btn primary", "data-key": "retry", onclick: function () { send(f.input); } },
              "Try again")));
  }
  function drawList() {
    D.keepingFocus(stage.list, function () {
      stage.list.textContent = "";
      append(stage.list, [S.turns.map(entry), S.pending ? pendingEntry() : null, S.failure ? failureEntry() : null]);
    });
    stage.place();
  }
  function clearConversation(id) {
    setThread(id);
    S.restoreError = "";
    S.focusTurn = null;
    S.turns = [];
    S.times = {};
    S.ratings = {};
    S.asked = {};
    D.keep("desk-times", null);
    S.replyTo = null;
    S.heldPatch = null;
    S.failure = null;
    S.change = null;
    S.picks = {};
    S.dismissed = {};
    stage.state.open = null;
    setDraft("");
  }
  function newConversation() {
    if (S.busy) return;
    clearConversation(null);
    refresh();
    box.focus();
    D.announce("Started a new conversation.");
  }

  var hero = el("div", { "class": "welcome ask-home" });
  var talk = el("div", { "class": "talk" });
  var dock = el("div", { "class": "dock" });
  var heroSlot = el("div", { "class": "hero-slot" });
  var exampleList = el("ul", { "class": "chips centred", "aria-label": "Example questions" });
  var coverage = el("div", { "class": "coverage" });
  var notice = el("div", {});
  append(hero, [el("span", { "class": "logo large", "aria-hidden": "true" }, el("i"), el("i"), el("i")),
    el("h1", {}, "Which ad should I run next?"), notice, exampleList, coverage, heroSlot]);  // the box stays at the bottom
  append(talk, [el("h1", { "class": "sr-only" }, "Conversation")]);
  var talkHead = el("div", { "class": "talk-head" }, el("button", { type: "button", "class": "btn light",
    "data-key": "new", onclick: newConversation }, "New conversation"));
  append(talk, [talkHead, stage.root]);
  append(stage.column, dock);

  function dataNotice() {
    var x = S.explore;
    if (S.restoring) return el("p", { "class": "quiet" }, "Restoring your conversation…");
    if (S.restoreError) return el("div", { "class": "banner wait" }, el("p", {}, S.restoreError));
    if (x.state === "error") return retryBox("explore", loadExplore);
    if (x.state === "ok" && x.data.coverage && !x.data.coverage.brands) {
      return el("div", { "class": "banner wait" }, el("p", {}, el("b", {}, "No dataset is loaded. "),
        "There is nothing to answer from until the desk is started with the evidence data."));
    }
    return null;
  }
  function drawHero() {
    var x = S.explore;
    notice.textContent = "";
    append(notice, dataNotice());
    exampleList.textContent = "";
    coverage.textContent = "";
    if (x.state === "ok") {
      append(exampleList, (x.data.examples || []).slice(0, 4).map(function (example) {
        return el("li", {}, el("button", { type: "button", "class": "suggest", onclick: function () {
          fill(example.message, null);
        } }, example.label));
      }));
      var c = x.data.coverage || {};
      append(coverage, el("p", { "class": "quiet" }, "Data: " + D.plural(c.brands || 0, "brand") + " · " +
        D.plural(c.scenarios || 0, "decision snapshot") + " · " + D.plural(c.ads || 0, "ad")));
    } else if (x.state !== "error") {
      append(coverage, el("p", { "class": "quiet" }, "Loading what the desk knows…"));
    }
    append(coverage, el("p", { "class": "links" }, el("a", { href: "#/explore" }, "Explore brands"),
      el("a", { href: "#/advanced" }, "Advanced: replay an original request")));
  }
  function drawAsk() {
    var empty = !S.turns.length && !S.pending && !S.failure;
    var wanted = empty ? heroSlot : dock;
    var screen = empty ? hero : talk;
    var typing = document.activeElement === box;
    if (composer.parentNode !== wanted) wanted.appendChild(composer);
    if (view.app.firstChild !== screen) {
      view.app.textContent = "";
      view.app.appendChild(screen);
    }
    if (empty) {
      view.app.classList.remove("wide");
      drawHero();
    }
    drawComposer();
    drawList();
    if (typing) box.focus({ preventScroll: true });
    grow();
  }

  /* ---------- Explore ---------- */
  function matches(text, parts) {
    return parts.join(" ").toLowerCase().indexOf(text) >= 0;
  }
  function searchField(label, value, onInput) {
    var input = el("input", { type: "search", "data-key": "search" });
    input.value = value;
    input.addEventListener("input", function () { onInput(input.value); });
    return el("label", { "class": "search" }, label, input);
  }
  function exploreList() {
    var brands = S.explore.data.brands || [], c = S.explore.data.coverage || {};
    var list = el("ul", { "class": "cards" }), found = el("p", { "class": "quiet", role: "status" });
    function show() {
      var text = S.exploreSearch.trim().toLowerCase();
      var hits = brands.filter(function (b) {
        return !text || matches(text, [b.brand, b.title, b.campaign_id].concat(b.regions || [], (b.ads || []).map(function (a) {
          return [a.ad_id, a.ad_label, a.format, a.ad_copy, a.cta].join(" ");
        })));
      });
      list.textContent = "";
      append(list, hits.map(function (b) {
        return el("li", { "class": "card" }, el("h2", {}, el("a", { href: "#/explore/" + encodeURIComponent(b.campaign_id) }, b.brand)),
          el("p", {}, b.title), el("p", { "class": "quiet" }, (b.regions || []).join(", ")),
          el("p", { "class": "quiet" }, D.plural((b.ads || []).length, "ad") + " · " + D.plural(b.scenarios, "decision snapshot")));
      }));
      found.textContent = hits.length ? D.plural(hits.length, "brand") + " shown"
        : "Nothing matches. Try a brand, a city, a format or an ad ID.";
    }
    var search = searchField("Search brand, place, ad or ID", S.exploreSearch, function (value) {
      S.exploreSearch = value;
      show();
    });
    show();
    return [el("div", { "class": "page-head" }, el("h1", {}, "Explore"), el("p", { "class": "quiet" },
      D.plural(c.brands || 0, "brand") + " · " + D.plural(c.scenarios || 0, "decision snapshot") + " · " + D.plural(c.ads || 0, "ad"))),
      search, found, list];
  }
  function brandView(id) {
    var b = (S.explore.data.brands || []).filter(function (k) { return k.campaign_id === id; })[0];
    if (!b) return [el("div", { "class": "page-head" }, el("h1", {}, "No campaign is called " + id + "."),
      el("a", { href: "#/explore", "class": "back" }, "All brands"))];
    var place = (b.regions || [])[0], there = place ? " in " + place : "";
    var questions = [["Find", "Which " + b.brand + " ads ran" + there + "?"],
      ["Compare", "Which " + b.brand + " ad worked best" + there + "?"],
      ["Plan", "What should I book for " + b.brand + there + "?"]];
    return [el("div", { "class": "page-head" }, el("p", {}, el("a", { href: "#/explore", "class": "back" }, "All brands")), el("h1", {}, b.brand),
        el("p", {}, b.title), el("p", { "class": "quiet" }, D.plural(b.scenarios, "decision snapshot") + " · " +
          D.plural((b.ads || []).length, "ad")),
        el("ul", { "class": "tags", "aria-label": "Places" }, (b.regions || []).map(function (r) { return el("li", {}, r); }))),
      el("section", { "class": "block" }, el("h2", {}, "Ask about " + b.brand),
        el("p", { "class": "quiet" }, "Choosing one fills the box on Ask. Nothing is sent until you press Send."),
        el("ul", { "class": "chips" }, questions.map(function (q) {
          return el("li", {}, el("button", { type: "button", "class": "suggest", onclick: function () {
            S.pendingFill = q[1];
            window.location.hash = "#/ask";
          } }, el("small", {}, q[0]), " " + q[1]));
        }))),
      (b.ads || []).length ? D.adGallery({ ads: b.ads }, b.ads) : null];
  }
  function drawExplore(id) {
    D.keepingFocus(view.app, function () {
      view.app.textContent = "";
      var x = S.explore;
      var body = x.state === "ok" ? (id ? brandView(id) : exploreList())
        : [el("div", { "class": "page-head" }, el("h1", {}, "Explore")),
          x.state === "error" ? retryBox("explore", loadExplore) : el("p", { "class": "quiet" }, "Loading brands…")];
      append(view.app, el("div", { "class": "page" }, body));
    });
  }

  /* ---------- Saved ---------- */
  /* Every conversation the desk holds, the one last asked in first. Read afresh on each visit: a new tab has no
     conversation of its own, and the one open here may have grown. */
  function loadSaved() {
    if (S.saved.state !== "ok") S.saved = { state: "loading" };
    api("GET", "/api/v1/threads").then(function (body) { S.saved = { state: "ok", data: body.sessions }; },
      function (problem) { S.saved = { state: "error", message: problem.message }; })
      .then(refresh);
  }
  function openSaved(id) {
    if (id !== S.threadId) {
      if (S.busy || S.restoring) {
        D.announce("Still waiting for the last answer.");
        return;
      }
      clearConversation(id);
      restore();
    }
    window.location.hash = "#/ask";
  }
  function savedWhen(iso) {
    var at = new Date(iso);
    return isNaN(at) ? "" : at.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  }
  function drawSaved() {
    D.keepingFocus(view.app, function () {
      view.app.textContent = "";
      var x = S.saved;
      var body = [el("div", { "class": "page-head" }, el("h1", {}, "Saved"),
        el("p", { "class": "quiet" }, "Every conversation on this computer, newest first. Open one to read it or carry on."))];
      if (x.state === "error") body.push(retryBox("saved", loadSaved));
      else if (x.state !== "ok") body.push(el("p", { "class": "quiet" }, "Reading the conversations…"));
      else if (!x.data.length) body.push(el("p", {}, "Nothing yet. ", el("a", { href: "#/ask" }, "Ask a question")));
      else {
        body.push(el("ol", { "class": "saved" }, x.data.map(function (s) {
          return el("li", {}, el("button", { type: "button", "class": "card saved-turn", "data-key": "saved-" + s.thread_id,
            onclick: function () { openSaved(s.thread_id); } },
            el("span", { "class": "mono-label" }, savedWhen(s.updated_at) + " · " + D.plural(s.turns, "answer")),
            el("b", {}, s.first_question || "Untitled conversation"),
            s.thread_id === S.threadId ? D.chip("Open now", "wait") : null));
        })));
        body.push(el("p", {}, el("button", { type: "button", "class": "btn light", "data-key": "new", onclick: function () {
          newConversation();
          window.location.hash = "#/ask";
        } }, "New conversation")));
      }
      append(view.app, el("div", { "class": "page" }, body));
    });
  }

  /* ---------- Advanced: replay an original request ---------- */
  function requestList() {
    var all = S.requests.data.requests || [];
    var list = el("ul", { "class": "requests" }), found = el("p", { "class": "quiet", role: "status" });
    function show() {
      var text = S.requestSearch.trim().toLowerCase();
      var hits = all.filter(function (r) { return !text || matches(text, [r.id, r.brand, r.as_of, r.question]); });
      list.textContent = "";
      append(list, hits.slice(0, 50).map(function (r) {
        return el("li", { "class": "card" }, el("p", { "class": "mono-label" }, r.brand + " · as of " + D.day(r.as_of, true)),
          el("p", {}, r.question), el("div", { "class": "card-foot" }, el("span", { "class": "mono quiet" }, r.id),
            el("button", { type: "button", "class": "btn light", "aria-label": "Replay request " + r.id, onclick: function () {
              if (S.busy) {
                D.announce("Still waiting for the last answer.");
                return;
              }
              S.replayed = r;
              window.location.hash = "#/ask";
            } }, "Replay this request")));
      }));
      found.textContent = hits.length > 50 ? "Showing 50 of " + D.count(hits.length) + ". Search to narrow."
        : D.plural(hits.length, "request") + " shown";
    }
    var search = searchField("Search brand, date, words or ID", S.requestSearch, function (value) {
      S.requestSearch = value;
      show();
    });
    show();
    return [search, found, list];
  }
  function drawAdvanced() {
    D.keepingFocus(view.app, function () {
      view.app.textContent = "";
      var x = S.requests;
      append(view.app, el("div", { "class": "page" }, el("div", { "class": "page-head" }, el("h1", {}, "Replay an original request"),
          el("p", { "class": "quiet" }, "Each is a request from the data set, with its own brand, places, cutoff, budget and limit."),
          el("p", { "class": "quiet" }, S.mode === "live" ? "Live mode is on: replaying calls a paid model." : "Offline: no model calls.")),
        x.state === "ok" ? requestList() : x.state === "error" ? retryBox("requests", loadRequests)
          : el("p", { "class": "quiet" }, "Loading requests…")));
    });
  }

  /* ---------- the router's side ---------- */
  function refresh() {
    if (view.screen === "ask") drawAsk();
    else if (view.screen === "explore") drawExplore(view.id);
    else if (view.screen === "saved") drawSaved();
    else if (view.screen === "advanced") drawAdvanced();
  }
  /* What Ask does on being opened; true when it has put the keyboard and the page where they belong. */
  function arrive() {
    if (S.replayed) {
      var r = S.replayed;
      S.replayed = null;
      send({ scenario_id: r.id, message: String(r.question).slice(0, LIMIT) });
    } else if (S.pendingFill) {
      var text = S.pendingFill;
      S.pendingFill = null;
      fill(text, "");
      return true;
    } else if (S.focusTurn && S.turns.length) {
      var id = S.focusTurn;
      S.focusTurn = null;
      var turn = S.turns[indexOf(id)];
      if (turn && stage.isWide() && D.opensItself(turn)) stage.show(id);
      var node = document.getElementById("turn-" + id);
      if (node) {
        node.querySelector("h2").focus({ preventScroll: true });
        node.scrollIntoView({ block: "start" });
        return true;
      }
    }
    return false;
  }
  D.live = {
    screens: ["ask", "explore", "saved", "advanced", "evaluator"],
    show: function (app, screen, id) {
      var moved = view.screen !== screen || view.id !== id;
      view.app = app;
      view.screen = screen;
      view.id = id;
      if (moved) {
        app.textContent = "";
        app.classList.remove("wide");
      }
      loadExplore();
      if (screen === "advanced") loadRequests();
      if (screen === "saved") loadSaved();
      if (screen === "evaluator") D.showSessions(app, id);
      refresh();
      return screen === "ask" && arrive();
    },
    leave: function () {
      view.screen = null;
      stage.state.open = null;
    }
  };
  restore();
})(Desk);
