// /wow/rank: the Spec boxes follow the chosen classes, and the Role boxes offer only the roles of
// the chosen classes and specs. The server renders the right state for the page it sends; this
// script keeps it right while boxes are clicked. Without JavaScript the form still works: press
// "Show" to refresh it.
// The guild list gets a search box, a line with the chosen guilds and the limit of names.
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

  function syncGuilds(filter) {
    var boxes = Array.from(filter.querySelectorAll('input[name="guilds"]'));
    var chosen = boxes.filter(function (box) { return box.checked; });
    // "No guild" is not a guild name: it does not count towards the limit.
    var names = chosen.filter(function (box) { return box.value !== "none"; });
    var full = names.length >= Number(filter.dataset.max);
    boxes.forEach(function (box) {
      box.disabled = full && !box.checked && box.value !== "none";
    });
    var line = filter.querySelector(".guild-selected");
    line.hidden = chosen.length === 0;
    line.textContent = "Selected: " + chosen.map(function (box) {
      return box.parentElement.querySelector(".guild-name").textContent;
    }).join(", ");
  }

  function searchGuilds(filter) {
    var wanted = filter.querySelector(".guild-search").value.trim().toLowerCase();
    var found = 0;
    filter.querySelectorAll(".guild-list label").forEach(function (row) {
      row.hidden = row.dataset.name.indexOf(wanted) === -1;
      if (!row.hidden) found += 1;
    });
    filter.querySelector(".guild-list").hidden = found === 0;
    filter.querySelector(".guild-empty").hidden = found > 0;
  }

  // Capture phase: this runs before htmx reads the form on the same "change" event.
  document.addEventListener("change", function (event) {
    var form = event.target.closest("#rank-form");
    if (!form) return;
    // The search box is not a filter: its "change" must not reach htmx.
    if (event.target.matches(".guild-search")) {
      event.stopPropagation();
      return;
    }
    sync(form);
    syncGuilds(form.querySelector(".guild-filter"));
  }, true);

  document.addEventListener("input", function (event) {
    if (event.target.matches(".guild-search")) searchGuilds(event.target.closest(".guild-filter"));
  });

  // Enter in the search box must not submit the form.
  document.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && event.target.matches(".guild-search")) event.preventDefault();
  });

  var filter = document.querySelector(".guild-filter");
  if (filter) {
    filter.querySelector(".guild-search").hidden = false;
    syncGuilds(filter);
  }
})();
