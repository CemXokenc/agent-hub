// The chat page. Without JavaScript it still works: the examples are links that fill the field,
// the form is posted and the page shows the last turn.
(function () {
  var form = document.getElementById("chat-form");
  if (!form) return;
  var input = form.querySelector('input[name="message"]');
  var sendError = document.getElementById("send-error");

  document.addEventListener("click", function (event) {
    var example = event.target.closest("a[data-example]");
    if (!example) return;
    event.preventDefault(); // a reload would drop the history on the screen
    input.value = example.textContent;
    example.closest("details").open = false;
    input.focus();
  });

  form.addEventListener("htmx:beforeRequest", function () { sendError.hidden = true; });

  form.addEventListener("htmx:afterRequest", function (event) {
    // Not successful: no answer or an error status. The text stays in the field.
    sendError.hidden = event.detail.successful;
    if (event.detail.successful) input.value = "";
  });

  // The field was disabled while waiting; give it the focus back and show the new answer.
  form.addEventListener("htmx:afterSettle", function () {
    var turns = document.querySelectorAll("#turns > .turn");
    if (turns.length) turns[turns.length - 1].scrollIntoView({ block: "start" });
    input.focus({ preventScroll: true });
  });
})();
