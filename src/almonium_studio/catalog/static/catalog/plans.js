// The dashboard's AI entry: a limit typed in its field is saved once the owner stops typing,
// and the entry is open after a save, or when the meters in the page heading are pressed, so
// a change is seen where it was made.
(function () {
  var timers = new WeakMap();

  document.addEventListener("change", function (event) {
    var field = event.target.closest("[data-submit-on-change]");
    if (!field || !field.form) return;
    clearTimeout(timers.get(field.form));
    timers.set(field.form, setTimeout(function () { field.form.requestSubmit(field.form.querySelector("button[value=limit]")); }, 900));
  });

  function openPlans() {
    var plans = document.getElementById("plans");
    if (plans) plans.open = true;
  }

  document.addEventListener("click", function (event) {
    if (event.target.closest("[data-open-plans]")) openPlans();
  });

  document.addEventListener("DOMContentLoaded", function () {
    if (location.hash === "#plans") openPlans();
  });
})();
