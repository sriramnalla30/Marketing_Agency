/* Campaign Desk: the small buttons under an answer. A button is drawn only when it is given something to do, so a
   saved or replayed record offers what can be done with it and nothing more. */
(function (D) {
  var el = D.el;
  var SVG = "http://www.w3.org/2000/svg";
  var ICONS = {
    copy: ["M10 8h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2z",
      "M4 16a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2"],
    done: ["M4 12l5 5L20 6"],
    up: ["M7 10v12", "M15 5.9 14 10h5.8a2 2 0 0 1 1.9 2.6l-2.3 8a2 2 0 0 1-1.9 1.4H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.8a2 2 0 0 0 1.8-1.1L12 2a3.1 3.1 0 0 1 3 3.9z"],
    down: ["M17 14V2", "M9 18.1 10 14H4.2a2 2 0 0 1-1.9-2.6l2.3-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.8a2 2 0 0 0-1.8 1.1L12 22a3.1 3.1 0 0 1-3-3.9z"],
    again: ["M17 2l4 4-4 4", "M3 11v-1a4 4 0 0 1 4-4h14", "M7 22l-4-4 4-4", "M21 13v1a4 4 0 0 1-4 4H3"],
    more: ["M5 12h.01", "M12 12h.01", "M19 12h.01"],
    share: ["M12 15V3", "M8 7l4-4 4 4", "M5 12v8h14v-8"],
    save: ["M12 3v12", "M8 11l4 4 4-4", "M5 20h14"],
    branch: ["M6 3v12", "M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z", "M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z", "M18 9a9 9 0 0 1-9 9"]
  };

  D.icon = function (name) {
    var svg = document.createElementNS(SVG, "svg");
    [["viewBox", "0 0 24 24"], ["class", "glyph glyph-" + name], ["aria-hidden", "true"], ["focusable", "false"]]
      .forEach(function (a) { svg.setAttribute(a[0], a[1]); });
    ICONS[name].forEach(function (d) {
      var path = document.createElementNS(SVG, "path");
      path.setAttribute("d", d);
      svg.appendChild(path);
    });
    return svg;
  };

  function iconButton(name, label, key, onClick) {
    return el("button", { type: "button", "class": "act", "aria-label": label, title: label, "data-key": key,
      onclick: onClick }, D.icon(name));
  }

  D.copyButton = function (text, label) {
    var button = iconButton("copy", label, "copy", function () {
      D.copy(text()).then(function (done) {
        button.title = done ? "Copied" : "Copy not allowed";
        if (done) button.replaceChild(D.icon("done"), button.firstChild);
        D.announce(done ? "Copied to the clipboard." : "This browser did not allow copying.");
        setTimeout(function () {
          button.title = label;
          button.replaceChild(D.icon("copy"), button.firstChild);
        }, 1800);
      });
    });
    return button;
  };

  /* ---------- the whole chat, to hand on or keep ---------- */
  D.chatText = function (turns) { return turns.map(D.summaryText).join("\n\n---\n\n") + "\n"; };

  D.chatMarkdown = function (turns) {
    var blocks = turns.map(function (turn) {
      var lines = D.summaryText(turn).split("\n").slice(2);  // without the desk's name and the question
      return "## " + (turn.question || turn.title || "Question") + "\n\n" + lines.join("  \n");
    });
    return "# Campaign Desk chat\n\n" + blocks.join("\n\n") + "\n";
  };

  D.download = function (name, type, text) {
    var url = URL.createObjectURL(new Blob([text], { type: type + ";charset=utf-8" }));
    var link = el("a", { href: url, download: name, "class": "sr-only" });
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  };

  /* ---------- the menu behind the three dots ---------- */
  function item(name, label, onClick) {
    var words = el("span", {}, label);
    return el("button", { type: "button", "class": "menu-item", "data-key": "menu-" + name, onclick: function (event) {
      var menu = event.currentTarget.closest("details.more");
      var said = onClick(words);
      if (!said) menu.open = false;
    } }, D.icon(name), words);
  }
  function more(options) {
    var summary = el("summary", { "class": "act", "aria-label": "More actions", title: "More actions", "data-key": "more" },
      D.icon("more"));
    var menu = el("div", { "class": "menu" },
      options.onShare ? item("share", "Share chat", function (words) {
        options.onShare().then(function (done) {
          words.textContent = done ? "Chat copied: paste to share" : "Copy not allowed";
          D.announce(done ? "The chat is on the clipboard." : "This browser did not allow copying.");
          setTimeout(function () {
            words.textContent = "Share chat";
            box.open = false;
          }, 1800);
        });
        return true;  // stays open to say what happened
      }) : null,
      options.onExport ? el("details", { "class": "submenu" },
        el("summary", { "class": "menu-item", "data-key": "menu-export" }, D.icon("save"), el("span", {}, "Export")),
        item("save", "Markdown", function () { options.onExport("md"); }),
        item("save", "JSON", function () { options.onExport("json"); })) : null,
      options.onBranch ? item("branch", "Branch from here", function () { options.onBranch(); }) : null);
    var box = el("details", { "class": "more" }, summary, menu);
    box.addEventListener("keydown", function (event) {
      if (event.key !== "Escape" || !box.open) return;
      box.open = false;
      summary.focus();
    });
    return box;
  }
  document.addEventListener("click", function (event) {
    document.querySelectorAll("details.more[open]").forEach(function (box) {
      if (!box.contains(event.target)) box.open = false;
    });
  });

  /* options: copy (a function giving the text, or null), rating ("up", "down" or none), onRate, onAgain, onShare,
     onExport, onBranch. */
  D.answerActions = function (options) {
    function thumb(value, label) {
      var on = options.rating === value;
      var button = iconButton(value, label, "rate-" + value, function () { options.onRate(on ? null : value); });
      button.setAttribute("aria-pressed", String(on));
      return button;
    }
    var buttons = [
      options.copy ? D.copyButton(options.copy, "Copy answer") : null,
      options.onRate ? thumb("up", "Good answer") : null,
      options.onRate ? thumb("down", "Bad answer") : null,
      options.onAgain ? iconButton("again", "Ask again (uses the model)", "again", options.onAgain) : null,
      options.onShare || options.onExport || options.onBranch ? more(options) : null
    ].filter(Boolean);
    return buttons.length ? el("div", { "class": "actions", role: "group", "aria-label": "Answer actions" }, buttons) : null;
  };
})(Desk);
