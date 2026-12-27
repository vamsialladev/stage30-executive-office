// The server decides everything that matters. This file only filters lists and sends forms.
(() => {
  "use strict";

  // Filter a list by the value of a select. Works in the read-only snapshot too.
  for (const select of document.querySelectorAll("select[data-filter]")) {
    const rows = [...document.querySelectorAll(`${select.dataset.filter} [data-group]`)];
    const empty = document.querySelector(select.dataset.empty);
    const count = document.querySelector(select.dataset.count);
    const apply = () => {
      let shown = 0;
      for (const row of rows) {
        const on = !select.value || row.dataset.group.split(" ").includes(select.value);
        row.hidden = !on;
        shown += on;
      }
      if (empty) empty.hidden = shown > 0;
      if (count) count.textContent = String(shown);
    };
    const wanted = new URLSearchParams(location.search).get(select.name);
    if (wanted && [...select.options].some((o) => o.value === wanted)) select.value = wanted;
    select.addEventListener("change", apply);
    apply();
  }

  // Letters only: the server refuses a key with 12 digits in a row, and random hex had one 2% of the time.
  const newKey = () => "web:" + [...crypto.getRandomValues(new Uint8Array(20))].map((b) => String.fromCharCode(97 + (b % 26))).join("");

  // Forms with data-api send JSON. One action key per form, so a double click or a retry has one effect.
  // A "plain" form sends only its own fields: Stage 24's action key belongs to the case, so a retry is safe anyway.
  const read = (f) => f.type === "checkbox" ? true : f.dataset.scale ? Math.round(Number(f.value) * Number(f.dataset.scale)) : f.value;
  for (const form of document.querySelectorAll("form[data-api]")) {
    const status = form.querySelector("[role=status]");
    const button = form.querySelector("button[type=submit]");
    let key = newKey();
    const say = (text, bad) => {
      status.classList.toggle("is-error", Boolean(bad));
      status.textContent = text;
    };
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      button.disabled = true;
      const body = form.dataset.kind === "scenario" ? { changes: {} } : form.dataset.kind === "plain" ? {} : { action_key: key };
      for (const field of form.elements) {
        if (!field.name || ((field.type === "radio" || field.type === "checkbox") && !field.checked)) continue;
        if (form.dataset.kind === "scenario") {
          const scaled = Number(field.value) * Number(field.dataset.scale || 1);
          body.changes[field.name] = Math.round(scaled * 1000) / 1000;
        } else if (field.name === "b_ids") {
          body.b_ids = field.value ? field.value.split(",") : [];
        } else {
          body[field.name] = read(field);
        }
      }
      try {
        const answer = await fetch(form.dataset.api, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
        });
        const data = await answer.json();
        if (!answer.ok) {
          say(form.dataset.error || data.error.message, true);
          button.disabled = false;
          key = answer.status < 500 ? newKey() : key;
          button.focus();
          return;
        }
        if (form.dataset.kind === "scenario") {
          location.assign(`${form.dataset.goto}?scenario=${encodeURIComponent(data.scenario_id)}`);
          return;
        }
        say((data.already_open && form.dataset.already) || (data.replayed && form.dataset.replayed) || form.dataset.done || `Saved. The case is now: ${data.state.replaceAll("_", " ")}.`);
        const state = document.querySelector("[data-state-text]");
        if (state && form.dataset.nextState) state.textContent = form.dataset.nextState;
        const next = form.querySelector("[data-reload]");
        if (next) { next.hidden = false; next.focus(); }
      } catch {
        // The request may or may not have arrived. The same key is kept, so trying again is safe.
        say(form.dataset.error || "The server did not answer. Try again: a repeat is safe.", true);
        button.disabled = false;
      }
    });
  }

  for (const select of document.querySelectorAll("select[data-autosubmit]")) {
    select.closest("form").querySelector("button").hidden = false;
  }
})();
