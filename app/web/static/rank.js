// /wow/rank: the Spec boxes follow the chosen classes, and the Role boxes offer only the roles of
// the chosen classes and specs. The server renders the right state for the page it sends; this
// script keeps it right while boxes are clicked. Without JavaScript the form still works: press
// "Show" to refresh it.
// The guild field gets a dropdown: it searches by the text after the last comma, and a click (or
// Enter) adds the guild to the field. Names can still be typed by hand.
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
    if (form) sync(form);
  }, true);

  var combo = document.querySelector(".combo");
  if (!combo) return;
  var input = combo.querySelector("input");
  var list = combo.querySelector(".combo-list");
  var options = Array.from(list.children);
  var active = null; // the option that Enter would add

  function known(name) {
    var wanted = name.trim().toLowerCase();
    return options.some(function (option) { return option.dataset.value.toLowerCase() === wanted; });
  }

  // The names before the last comma are chosen; the rest is what the visitor is searching for.
  function parts() {
    var names = input.value.split(",");
    var search = names.pop().trim().toLowerCase();
    names = names.map(function (name) { return name.trim(); }).filter(Boolean);
    return { names: names, search: search };
  }

  function highlight(option) {
    if (active) active.removeAttribute("aria-selected");
    active = option;
    if (!option) return input.removeAttribute("aria-activedescendant");
    option.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", option.id);
    option.scrollIntoView({ block: "nearest" });
  }

  function visible() {
    return options.filter(function (option) { return !option.hidden; });
  }

  function refresh() {
    var typed = parts();
    var chosen = typed.names.map(function (name) { return name.toLowerCase(); });
    // "none" is not a guild name: it does not count towards the limit.
    var full = chosen.filter(function (name) { return name !== "none"; }).length >= Number(combo.dataset.max);
    options.forEach(function (option) {
      option.hidden = full || chosen.indexOf(option.dataset.value.toLowerCase()) !== -1 ||
        option.dataset.name.indexOf(typed.search) === -1;
    });
    list.hidden = visible().length === 0;
    input.setAttribute("aria-expanded", String(!list.hidden));
    highlight(typed.search && !list.hidden ? visible()[0] : null);
  }

  function close() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    highlight(null);
  }

  function add(option) {
    input.value = parts().names.concat(option.dataset.value).join(", ") + ", ";
    refresh();
    list.scrollTop = 0;
    input.dispatchEvent(new Event("change", { bubbles: true })); // htmx reloads the table
  }

  input.setAttribute("role", "combobox");
  input.setAttribute("aria-controls", list.id);
  input.setAttribute("aria-expanded", "false");

  input.addEventListener("focus", function () {
    // A complete name at the end gets its comma, so that the list offers the next guild.
    var last = input.value.split(",").pop();
    if (known(last)) input.value += ", ";
    refresh();
  });
  input.addEventListener("click", refresh);
  input.addEventListener("input", refresh);
  input.addEventListener("blur", function () {
    input.value = input.value.replace(/[,\s]+$/, "");
    close();
  });

  input.addEventListener("keydown", function (event) {
    if (event.key === "Escape") return close();
    if (event.key === "Enter") {
      if (!active) return close(); // nothing to add: the form is submitted
      event.preventDefault();
      return add(active);
    }
    var step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    if (list.hidden) return refresh();
    var shown = visible();
    var next = shown.indexOf(active) + step;
    highlight(shown[Math.max(0, Math.min(next, shown.length - 1))]);
  });

  // The press must not take the focus from the field, or the list closes before the click.
  list.addEventListener("mousedown", function (event) { event.preventDefault(); });
  list.addEventListener("click", function (event) {
    var option = event.target.closest("li");
    if (option) add(option);
  });
})();
