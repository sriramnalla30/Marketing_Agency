/* Campaign Desk, public demo: clickable paths through precomputed answers. No server, no model, no text box. */
(function (D) {
  var el = D.el, append = D.append;
  var replay = D.block("replay");
  if (!replay) return;
  var app = document.getElementById("app");
  var actions = replay.actions, turns = {}, work = {}, shown = [];
  Object.keys(actions).forEach(function (id) {
    actions[id].turn = D.normalize(actions[id].turn);
    turns[actions[id].turn.turn_id] = actions[id].turn;
  });
  var stage = D.stage(function (id) { return turns[id]; }, function () {
    return shown.map(function (id) { return actions[id].turn; });
  });

  function actionButton(id, key) {
    var done = shown.indexOf(id) >= 0;
    return el("li", {}, el("button", { type: "button", "class": "suggest", "data-key": key + "-" + id,
      onclick: function () { play(id); } }, actions[id].label, done ? el("small", {}, " (shown)") : null));
  }
  var starts = el("ul", { "class": "chips centred", "aria-label": "Choose a question" });
  var reset = el("button", { type: "button", "class": "btn light", hidden: true, onclick: startOver }, "Start over");

  function entry(id, i) {
    var action = actions[id];
    return D.answerEntry(action.turn, { number: i + 1, work: work, onOpen: stage.open,
      branchOf: action.parent ? shown.indexOf(action.parent) + 1 : null,
      extra: el("div", { "class": "next" }, el("p", { "class": "mono-label" }, "Next"),
        el("ul", { "class": "chips" }, action.next.map(function (next) { return actionButton(next, "next"); }))) });
  }
  function render() {
    starts.textContent = "";
    append(starts, replay.start.map(function (id) { return actionButton(id, "start"); }));
    D.keepingFocus(stage.list, function () {
      stage.list.textContent = "";
      append(stage.list, shown.map(entry));
    });
    stage.place();
    reset.hidden = !shown.length;
  }
  function play(id) {
    var fresh = shown.indexOf(id) < 0;
    if (fresh) {
      shown.push(id);
      render();
    }
    var turn = actions[id].turn, node = document.getElementById("turn-" + turn.turn_id);
    if (stage.isWide()) stage.show(turn.turn_id);
    node.querySelector("h2").focus({ preventScroll: true });
    node.scrollIntoView({ block: "start" });
    D.announce((fresh ? "Answer shown: " : "Back to: ") + D.turnTitle(turn) + ". " + turn.message);
  }
  function startOver() {
    shown = [];
    work = {};
    stage.state.open = null;
    render();
    starts.querySelector("button").focus();
    window.scrollTo(0, 0);
    D.announce("Cleared. Choose a question.");
  }

  document.getElementById("nav").appendChild(el("span", { "class": "badge" }, "Precomputed example"));
  append(app, [el("div", { "class": "welcome" }, el("span", { "class": "logo large", "aria-hidden": "true" }, el("i"), el("i"), el("i")),
      el("h1", {}, "Which ad should I run next?"),
      el("p", { "class": "lede" }, replay.brand + ", a fictional brand · " + replay.placement),
      el("p", { "class": "quiet narrow" }, replay.disclaimer), starts),
    stage.root,
    el("div", { "class": "after" }, reset),
    el("footer", {}, "Precomputed example. This page works offline and sends nothing anywhere.")]);
  document.title = "Precomputed example · Campaign Desk";
  render();
})(Desk);
