/* Campaign Desk, Evaluator: every chat is a session, one row each, with room to its right for evals.
   A session opens to its chat as it happened. Reading only: nothing here sends a question. */
(function (D) {
  var el = D.el, append = D.append;

  /* One column per eval, each { label: "...", cell: function (session) {...} }. None is written yet. */
  var EVALS = [];
  var PENDING = [{ label: "Evals", cell: function () { return el("span", { "class": "quiet" }, "Not set up yet"); } }];

  function when(iso) {
    var at = new Date(iso);
    return isNaN(at) ? "" : at.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  }

  function sessionTable(sessions) {
    var columns = EVALS.length ? EVALS : PENDING;
    return el("div", { "class": "scroll" }, el("table", { "class": "sessions" },
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Session ID"),
        columns.map(function (c) { return el("th", { scope: "col" }, c.label); }))),
      el("tbody", {}, sessions.map(function (s) {
        var href = "#/evaluator/" + encodeURIComponent(s.thread_id);
        return el("tr", { onclick: function (event) { if (!event.target.closest("a")) window.location.hash = href; } },
          el("th", { scope: "row" },
            el("a", { href: href, "data-key": "session-" + s.thread_id }, el("span", { "class": "mono" }, s.thread_id)),
            el("span", {}, s.first_question),
            el("span", { "class": "quiet" }, D.plural(s.turns, "answer") + " · started " + when(s.started_at))),
          columns.map(function (c) { return el("td", {}, c.cell(s)); }));
      }))));
  }

  /* The page itself. `sessions` is null while there is no list to show; `note` then says why. */
  D.sessionsPage = function (sessions, note) {
    var body = note || (!sessions ? el("p", { "class": "sub" }, "Sessions are listed when the desk server runs: python code/scripts/serve_ui.py.")
      : sessions.length ? sessionTable(sessions)
        : el("p", { "class": "sub" }, "No chat yet. ", el("a", { href: "#/ask" }, "Ask a question"), " and it appears here."));
    return [el("div", { "class": "hero reveal" },
      el("h1", {}, sessions ? D.plural(sessions.length, "chat session") + "." : "Chat sessions."),
      el("p", { "class": "sub" }, "Each row is one chat. Open a session to read it as it happened. Evals are added as columns on the right.")),
    el("section", {}, el("h2", {}, "Sessions"), body)];
  };

  if (!D.api) return;  // the standalone page has no desk to read from

  var view = { app: null, id: "", visit: 0 }, turns = [], work = {};
  var stage = D.stage(function (id) { return turns.filter(function (t) { return t.turn_id === id; })[0]; },
    function () { return turns; });
  var head = el("div", { "class": "session-head" });
  stage.column.insertBefore(head, stage.list);  // heads the column of answers, not the window

  function draw(nodes) {
    view.app.textContent = "";
    view.app.classList.remove("wide");
    append(view.app, nodes);
  }

  function entry(turn, i) {
    var ids = turns.map(function (t) { return t.turn_id; });
    var parent = turn.parent_turn_id ? ids.indexOf(turn.parent_turn_id) : -1;
    var latest = turns[turns.length - 1];
    return D.answerEntry(turn, {  // no handler that would send anything: the record is only read
      number: i + 1, branchOf: parent >= 0 && parent !== i - 1 ? parent + 1 : null, work: work, onOpen: stage.open,
      stale: !!(turn.data_version && latest.data_version && turn.data_version !== latest.data_version),
      answered: turns.some(function (t) { return t.parent_turn_id === turn.turn_id && t.status !== "failed"; })
    });
  }

  function chat(id) {
    head.textContent = "";
    append(head, [el("p", {}, el("a", { href: "#/evaluator", "class": "back" }, "All sessions")),
      el("h1", { "class": "sr-only" }, "Session " + id),
      el("p", { "class": "mono quiet" }, "Session " + id + " · " + D.plural(turns.length, "answer"))]);
    draw(el("div", { "class": "talk" }, stage.root));
    stage.list.textContent = "";
    append(stage.list, turns.map(entry));
    var last = turns[turns.length - 1];
    stage.state.tab = "summary";
    stage.state.open = last && stage.isWide() && D.opensItself(last) ? last.turn_id : null;
    stage.place();
  }

  function message(id, text) {
    draw(el("div", { "class": "page" }, el("p", {}, el("a", { href: "#/evaluator", "class": "back" }, "All sessions")),
      el("p", { "class": id ? "quiet" : "sub" }, text)));
  }

  /* `id` is empty for the list. Read afresh on every visit: a chat may have grown since the last one. */
  D.showSessions = function (app, id) {
    var visit = ++view.visit;
    view.app = app;
    view.id = id;
    function current() { return visit === view.visit && /^#\/?evaluator([\/?]|$)/.test(window.location.hash); }
    function list(sessions, note) { draw(el("div", { "class": "desk" }, D.sessionsPage(sessions, note))); }
    if (!id) {
      list(null, el("p", { "class": "quiet" }, "Reading the sessions…"));
      D.api("GET", "/api/v1/threads").then(function (body) {
        if (current()) list(body.sessions);
      }, function (problem) {
        if (current()) list(null, el("div", { "class": "banner fail" }, el("p", {}, el("b", {}, "Not loaded. "), problem.message)));
      });
      return;
    }
    message(id, "Reading the session…");
    D.api("GET", "/api/v1/threads/" + encodeURIComponent(id)).then(function (body) {
      if (!current()) return;
      turns = (body.turns || []).map(D.normalize);
      work = {};
      chat(id);
    }).catch(function (problem) {
      if (current()) message(id, problem.status === 404 ? "No session has the ID " + id + "." : "Not loaded. " + problem.message);
    });
  };
})(Desk);
