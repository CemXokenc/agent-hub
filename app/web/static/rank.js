// /wow/rank: the Spec list follows the chosen Class (only the specs of that class; no class, no
// spec). The server renders the right list for the page it sends; this script only keeps it right
// when the class changes. Without JavaScript the form still works: press "Show" to refresh it.
(function () {
  var form = document.getElementById("rank-form");
  if (!form) return;
  var classSelect = form.elements["class"];
  var specSelect = form.elements["spec"];
  var specs = JSON.parse(specSelect.dataset.specs);

  classSelect.addEventListener("change", function () {
    var names = specs[classSelect.value] || [];
    var chosen = specSelect.value;
    specSelect.replaceChildren(new Option("Any", ""));
    names.forEach(function (name) {
      specSelect.add(new Option(name, name, false, name === chosen));
    });
    specSelect.disabled = names.length === 0;
  });
})();
