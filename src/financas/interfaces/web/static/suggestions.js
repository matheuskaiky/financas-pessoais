// Smart suggestions for the entry forms: under a field a small listbox offers what the user habitually
// types. Two kinds of field, both from JSON data blocks already in the page (no request per key):
//  - the description (input[data-suggest]): the habits of #suggestions-data, per flow (expense, income,
//    transfer). Picking one fills the category, account(s), payment method, note and, while the amount is
//    empty, the habitual amount. Edit forms mark the field data-suggest-cascade="no": they only get the
//    text. A field can pin its flow with data-flow; otherwise the "kind" radio of its form decides.
//  - the merchant (input[data-suggest-merchant]): the user's whole catalogue (#merchants-data), any
//    account, accent- and case-insensitive; picking one only fills the text.
// It is our own listbox (not the browser's <datalist>, which is removed from the merchant field once this
// runs), so it looks and behaves the same everywhere. Mouse, touch and keyboard (up, down, Enter, Esc).
(function () {
  "use strict";
  var MAX_ITEMS = 8;
  var FIELD = "input[data-suggest], input[data-suggest-merchant]";
  var cache = {};

  function block(id) {  // parsed again only when the block changes (a swap may replace it)
    var node = document.getElementById(id);
    if (!node) return null;
    var hit = cache[id];
    if (!hit || hit.node !== node || hit.text !== node.textContent) {
      var value = null;
      try { value = JSON.parse(node.textContent || "null"); } catch (e) { value = null; }
      hit = cache[id] = { node: node, text: node.textContent, value: value };
    }
    return hit.value;
  }
  function fold(text) {
    return String(text || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();
  }
  function isMerchant(input) { return input.hasAttribute("data-suggest-merchant"); }
  function flowOf(input) {
    if (input.dataset.flow) return input.dataset.flow;
    var form = input.closest("form");
    var kind = form && form.querySelector('input[name="kind"]:checked');
    if (!kind) return null;
    return kind.value === "income" || kind.value === "expense" || kind.value === "transfer" ? kind.value : null;
  }
  // the best suggestion of each description (the list arrives scored, best first)
  function distinct(flow) {
    var all = block("suggestions-data"), seen = {}, out = [];
    ((all && all[flow]) || []).forEach(function (s) {
      // one line per description; a transfer habit is the description between the same two accounts
      var key = fold(s.description) + (flow === "transfer" ? "|" + (s.account_id || "") + "|" + (s.to_account_id || "") : "");
      if (!seen[key]) { seen[key] = true; out.push(s); }
    });
    return out;
  }
  function describe(s) {
    if (s.flow === "transfer") {
      var route = [s.account_name || "conta não controlada", s.to_account_name || "conta não controlada"].join(" → ");
      return [route, s.habitual_amount ? "R$ " + s.habitual_amount : ""].filter(Boolean).join(" · ");
    }
    var parts = [s.category_name, s.account_name, s.payment_label];
    if (s.habitual_amount) parts.push("R$ " + s.habitual_amount);
    return parts.filter(Boolean).join(" · ");
  }
  // what the list shows for the text typed: [{title, meta, habit}] (habit: the suggestion, descriptions only)
  function candidates(input, text) {
    var key = fold(text);
    if (isMerchant(input)) {
      var catalogue = block("merchants-data") || [];
      return catalogue.filter(function (m) { return !key || fold(m.name).indexOf(key) > -1; })
        .filter(function (m) { return fold(m.name) !== key || !key; })
        .slice(0, MAX_ITEMS)
        .map(function (m) { return { title: m.name, meta: m.count + (m.count === 1 ? " lançamento" : " lançamentos"), icon: "🏪" }; });
    }
    var flow = flowOf(input);
    if (!flow) return [];
    return distinct(flow).filter(function (s) { return !key || fold(s.description).indexOf(key) > -1; })
      .filter(function (s) { return fold(s.description) !== key || !key; })
      .slice(0, MAX_ITEMS)
      .map(function (s) { return { title: s.description, meta: describe(s), habit: s, icon: s.flow === "transfer" ? "↔" : "" }; });
  }
  function exactHabit(input, text) {
    var flow = flowOf(input), key = fold(text);
    if (!flow || !key || isMerchant(input)) return null;
    return distinct(flow).filter(function (s) { return fold(s.description) === key; })[0] || null;
  }

  // --- the listbox ---------------------------------------------------------------------------
  var state = { items: [], active: -1 };

  function box(input) { return input.parentElement && input.parentElement.querySelector(".suggest-list"); }
  function close(input) {
    var list = box(input);
    if (list) { list.hidden = true; list.replaceChildren(); }
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    state.items = []; state.active = -1;
  }
  function open(input) {
    var list = box(input);
    if (!list) return;
    var items = candidates(input, input.value);
    if (!items.length) { close(input); return; }
    state.items = items; state.active = -1;
    list.replaceChildren();
    items.forEach(function (item, index) {
      var li = document.createElement("li");
      li.id = (input.name || "field") + "-suggestion-" + index;
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", "false");
      li.setAttribute("data-index", String(index));
      var title = document.createElement("span");
      title.className = "suggest-title";
      title.textContent = (item.icon ? item.icon + " " : "") + item.title;
      var meta = document.createElement("small");
      meta.className = "suggest-meta";
      meta.textContent = item.meta;
      li.appendChild(title); li.appendChild(meta);
      list.appendChild(li);
    });
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }
  function highlight(input, index) {
    var list = box(input);
    if (!list) return;
    state.active = (index + state.items.length) % state.items.length;
    Array.prototype.forEach.call(list.children, function (li, i) {
      li.setAttribute("aria-selected", i === state.active ? "true" : "false");
      if (i === state.active) { input.setAttribute("aria-activedescendant", li.id); li.scrollIntoView({ block: "nearest" }); }
    });
  }

  function usable(option) { return option && !option.disabled && !option.hidden; }
  function choose(form, name, value) {  // set a <select> to an option the form really offers
    var select = form.querySelector('select[name="' + name + '"]');
    if (!select || !value || select.disabled) return false;
    var option = Array.prototype.filter.call(select.options, function (o) { return o.value === value; })[0];
    if (!usable(option) || select.value === value) return false;
    select.value = value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }
  function fillAmount(form, s) {
    var amount = form.querySelector('input[name="amount"]');
    if (amount && s.habitual_amount && !amount.value.trim()) {
      amount.value = s.habitual_amount;
      amount.dispatchEvent(new Event("input", { bubbles: true }));  // the money mask and the items editor read it
    }
  }
  function applyTransfer(form, s) {
    choose(form, "from_account", s.account_id);
    choose(form, "to_account", s.to_account_id);  // the note field follows the accounts
    var holding = form.querySelector('select[name="holding_id"]');
    if (holding && s.holding_id) {
      var there = Array.prototype.filter.call(holding.options, function (o) { return o.value === s.holding_id; })[0];
      if (usable(there)) holding.value = s.holding_id;
    }
    fillAmount(form, s);
  }
  function apply(form, s) {
    if (s.flow === "transfer") { applyTransfer(form, s); return; }
    var category = form.querySelector('select[name="category_id"]');
    if (category && !category.disabled && s.category_id) {
      var wanted = Array.prototype.filter.call(category.options, function (o) { return o.value === s.category_id; })[0];
      if (usable(wanted)) category.value = s.category_id;
    }
    choose(form, "account_id", s.account_id);  // the method field follows the account
    var method = s.payment_method && form.querySelector('input[name="payment_method"][value="' + s.payment_method + '"]');
    if (method && !method.disabled) method.checked = true;
    fillAmount(form, s);
  }
  function pick(input, item) {
    var form = input.closest("form");
    input.value = item.title;
    close(input);
    if (item.habit && form && input.dataset.suggestCascade !== "no") apply(form, item.habit);
    // the category field asks the server for its suggestion on "change", now with the category we set
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function isField(target) { return target instanceof Element && target.matches(FIELD); }

  document.addEventListener("focusin", function (event) { if (isField(event.target)) open(event.target); });
  document.addEventListener("input", function (event) { if (isField(event.target)) open(event.target); });
  document.addEventListener("focusout", function (event) { if (isField(event.target)) close(event.target); });
  // mousedown (not click): it runs before the field loses focus, so the list is still there to read
  document.addEventListener("mousedown", function (event) {
    var target = event.target instanceof Element ? event.target : null;
    var item = target && target.closest(".suggest-list li[data-index]");
    if (!item) return;
    event.preventDefault();
    var host = item.closest(".suggest-host"), input = host && host.querySelector(FIELD);
    var chosen = input && state.items[Number(item.getAttribute("data-index"))];
    if (input && chosen) pick(input, chosen);
  });
  document.addEventListener("keydown", function (event) {
    if (!isField(event.target)) return;
    var input = event.target, list = box(input), isOpen = list && !list.hidden;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      if (!isOpen) open(input);
      if (state.items.length) { event.preventDefault(); highlight(input, state.active + (event.key === "ArrowDown" ? 1 : -1)); }
    } else if (event.key === "Enter" && isOpen && state.active > -1) {
      event.preventDefault();  // choose the highlighted suggestion instead of submitting the form
      pick(input, state.items[state.active]);
    } else if (event.key === "Escape" && isOpen) {
      event.preventDefault(); event.stopPropagation();
      close(input);
    }
  }, true);
  // a typed, committed description that is already a known habit fills the rest too
  document.addEventListener("change", function (event) {
    var target = event.target;
    if (!isField(target) || isMerchant(target) || target.dataset.suggestCascade === "no") return;
    var form = target.closest("form"), found = form && exactHabit(target, target.value);
    if (found) apply(form, found);
  });
  // toggling Despesa/Receita/Transf.: a list left open belongs to the other flow
  document.addEventListener("change", function (event) {
    var target = event.target instanceof Element ? event.target : null;
    if (!target || !target.matches('input[name="kind"]')) return;
    var form = target.closest("form");
    if (form) form.querySelectorAll(FIELD).forEach(close);
  });
  // the merchant field uses our dropdown: drop the browser's own list (the datalist stays for no-script pages)
  function enhance(root) {
    (root && root.querySelectorAll ? root : document).querySelectorAll("input[data-suggest-merchant][list]").forEach(function (input) {
      input.removeAttribute("list");
    });
  }
  // a swap or a reset must not leave a stale list behind
  function reset() { document.querySelectorAll(FIELD).forEach(close); }
  document.addEventListener("htmx:afterSwap", function (event) { enhance(event.target); reset(); });
  document.addEventListener("reset", reset);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { enhance(document); });
  else enhance(document);
})();
