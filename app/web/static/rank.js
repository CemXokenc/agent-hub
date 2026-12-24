// /wow/rank: the Spec boxes follow the chosen classes, and the Role boxes offer only the roles of
// the chosen classes and specs. The server renders the right state for the page it sends; this
// script keeps it right while boxes are clicked. Without JavaScript the form still works: press
// "Show" to refresh it.
// The guild field becomes an autocomplete: the list searches by any part of a name, a picked guild
// becomes a chip, and only guilds of the list can be picked. Without JavaScript it stays a text
// field for names separated by commas.
(function () {
  function sync(form) {
    var classes = Array.from(form.querySelectorAll('input[name="class"]:checked'), function (box) {
      return box.value;
    });
    var roles = new Set();
    form.querySelectorAll(".spec-row").forEach(function (row) {
      var shown = classes.indexOf(row.dataset.class) !== -1;
      var specs = Array.from(row.querySelectorAll("input"));
      row.hidden = !shown;
      specs.forEach(function (box) {
        box.disabled = !shown;
        if (!shown) box.checked = false;
      });
      if (!shown) return;
      // A class without a chosen spec counts with all its specs.
      var chosen = specs.filter(function (box) { return box.checked; });
      (chosen.length ? chosen : specs).forEach(function (box) { roles.add(box.dataset.role); });
    });
    form.querySelector(".hint").hidden = classes.length > 0;
    form.querySelectorAll('input[name="role"]').forEach(function (box) {
      box.disabled = classes.length > 0 && !roles.has(box.value);
      if (box.disabled) box.checked = false;
    });
  }

  // Capture phase: this runs before htmx reads the form on the same "change" event.
  document.addEventListener("change", function (event) {
    var form = event.target.closest("#rank-form");
    if (!form) return;
    // Typed text is only a search: its "change" must not reach htmx.
    if (event.target.matches(".combo input[type='text']")) return event.stopPropagation();
    sync(form);
  }, true);

  // "Back" restores a copy of the page without the listeners below: load it anew instead.
  document.addEventListener("htmx:historyRestore", function () { location.reload(); });

  var combo = document.querySelector(".combo");
  if (!combo) return;
  var box = combo.querySelector(".combo-box");
  var input = box.querySelector("input");
  var toggle = box.querySelector(".combo-toggle");
  var list = combo.querySelector(".combo-list");
  var note = list.querySelector(".combo-note");
  var options = Array.from(list.querySelectorAll('[role="option"]'));
  var active = null; // the option that Enter would pick

  // What the form sends: the chosen names joined with commas.
  var field = document.createElement("input");
  field.type = "hidden";
  field.name = input.name;
  var chosen = input.value.split(",").filter(Boolean);
  input.removeAttribute("name");
  input.value = "";
  combo.appendChild(field);

  function find(value) {
    var wanted = value.toLowerCase();
    return options.find(function (option) { return option.dataset.value.toLowerCase() === wanted; });
  }

  function label(value) {
    var option = find(value);
    // A name from an old link may be unknown: it gets a chip too, so that it can be removed.
    return option ? option.querySelector(".guild-name").textContent : value;
  }

  function render() {
    box.querySelectorAll(".chip").forEach(function (chip) { chip.remove(); });
    chosen.forEach(function (value) {
      var chip = document.createElement("span");
      var remove = document.createElement("button");
      chip.className = "chip";
      chip.textContent = label(value);
      remove.type = "button";
      remove.textContent = "×";
      remove.setAttribute("aria-label", "Remove " + label(value));
      remove.addEventListener("click", function () {
        choose(chosen.filter(function (other) { return other !== value; }));
      });
      chip.appendChild(remove);
      box.insertBefore(chip, input);
    });
    input.placeholder = chosen.length ? "" : "Start typing a guild name";
    field.value = chosen.join(",");
    field.disabled = chosen.length === 0; // no guild chosen: nothing is sent
  }

  function choose(names) {
    chosen = names;
    render();
    field.dispatchEvent(new Event("change", { bubbles: true })); // htmx reloads the table
  }

  // The name of an option, with the searched part in bold.
  function mark(option, search) {
    var target = option.querySelector(".guild-name");
    var name = target.textContent;
    var from = name.toLowerCase().indexOf(search);
    if (!search || from === -1) return target.replaceChildren(name);
    var bold = document.createElement("b");
    bold.textContent = name.slice(from, from + search.length);
    target.replaceChildren(name.slice(0, from), bold, name.slice(from + search.length));
  }

  function visible() {
    return options.filter(function (option) { return !option.hidden; });
  }

  function highlight(option) {
    if (active) active.removeAttribute("aria-selected");
    active = option || null;
    if (!active) return input.removeAttribute("aria-activedescendant");
    active.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", active.id);
    active.scrollIntoView({ block: "nearest" });
  }

  function open() {
    var search = input.value.trim().toLowerCase();
    var taken = chosen.map(function (value) { return value.toLowerCase(); });
    // "none" is not a guild name: it does not count towards the limit.
    var limit = Number(combo.dataset.max);
    var full = taken.filter(function (value) { return value !== "none"; }).length >= limit;
    options.forEach(function (option) {
      option.hidden = full || taken.indexOf(option.dataset.value.toLowerCase()) !== -1 ||
        option.dataset.name.indexOf(search) === -1;
      mark(option, search);
    });
    note.hidden = visible().length > 0;
    note.textContent = full ? "At most " + limit + " guilds." : "No matching guilds.";
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    list.scrollTop = 0;
    highlight(search ? visible()[0] : null);
  }

  function close() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    highlight(null);
  }

  function pick(option) {
    input.value = "";
    close();
    choose(chosen.concat(option.dataset.value));
  }

  box.classList.add("enhanced");
  toggle.hidden = false;
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-controls", list.id);
  input.setAttribute("aria-expanded", "false");
  render();

  input.addEventListener("focus", open);
  input.addEventListener("click", open);
  input.addEventListener("input", open);
  input.addEventListener("blur", function () {
    input.value = ""; // an unfinished search is not a filter
    close();
  });
  input.addEventListener("keydown", function (event) {
    if (event.key === "Escape") return close();
    if (event.key === "Backspace" && !input.value && chosen.length) return choose(chosen.slice(0, -1));
    if (event.key === "Enter") {
      // While the list is open, Enter never submits half a name.
      if (list.hidden) return;
      event.preventDefault();
      return active ? pick(active) : close();
    }
    var step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    if (list.hidden) return open();
    var shown = visible();
    highlight(shown[Math.max(0, Math.min(shown.indexOf(active) + step, shown.length - 1))]);
  });

  // A press on the box or the list must not take the focus from the field (the list would close).
  [box, list].forEach(function (part) {
    part.addEventListener("mousedown", function (event) {
      if (event.target !== input) event.preventDefault();
    });
  });
  toggle.addEventListener("click", function () {
    if (!list.hidden) return close();
    input.focus();
    open();
  });
  list.addEventListener("click", function (event) {
    var option = event.target.closest('[role="option"]');
    if (option) pick(option);
  });
})();
