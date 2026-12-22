(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };

  // Mobile menu
  var side = $("sidebar"), btn = $("menuBtn");
  if (btn && side) {
    btn.addEventListener("click", function (e) { e.stopPropagation(); side.classList.toggle("open"); });
    document.addEventListener("click", function (e) { if (!side.contains(e.target)) side.classList.remove("open"); });
  }

  // Attendance sheet
  function count() {
    var el = $("attCounter"); if (!el) return;
    var c = { P: 0, A: 0, L: 0 };
    document.querySelectorAll(".seg input:checked").forEach(function (r) { c[r.value]++; });
    el.textContent = c.P + " present, " + c.A + " absent, " + c.L + " late";
  }
  document.querySelectorAll("[data-mark-all]").forEach(function (b) {
    b.addEventListener("click", function () {
      document.querySelectorAll('.seg input[value="' + b.dataset.markAll + '"]').forEach(function (r) { r.checked = true; });
      count();
    });
  });
  document.querySelectorAll(".seg input").forEach(function (r) { r.addEventListener("change", count); });
  count();
  document.querySelectorAll("form[data-autosubmit] select").forEach(function (s) {
    s.addEventListener("change", function () { s.form.submit(); });
  });

  // One tooltip for every chart mark that carries data-tip
  var tip;
  function hide() { if (tip) { tip.remove(); tip = null; } }
  function show(e) {
    var t = e.target.closest && e.target.closest("[data-tip]"); hide(); if (!t) return;
    tip = document.createElement("div"); tip.className = "tip"; tip.textContent = t.dataset.tip; document.body.appendChild(tip);
    var r = (t.querySelector("circle") || t).getBoundingClientRect(), w = tip.offsetWidth;
    tip.style.left = Math.max(6, Math.min(innerWidth - w - 6, r.left + r.width / 2 - w / 2)) + "px";
    tip.style.top = (r.top > 46 ? r.top - tip.offsetHeight - 7 : r.bottom + 7) + "px";
  }
  document.addEventListener("mouseover", show); document.addEventListener("focusin", show);
  document.addEventListener("focusout", hide); document.addEventListener("scroll", hide, true);

  // School assistant
  var chat = $("chat"); if (!chat) return;
  var log = $("chatLog"), form = $("chatForm"), input = $("chatInput"), opener = $("chatOpen"), loaded = false, busy = false;

  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; }
  function bubble(who, text) { var b = el("div", "bubble " + who, text); log.appendChild(b); log.scrollTop = log.scrollHeight; return b; }
  function chips(list) {
    log.querySelectorAll(".chips").forEach(function (c) { c.remove(); });
    if (!list || !list.length) return;
    var box = el("div", "chips");
    list.forEach(function (q) { var b = el("button", "", q); b.type = "button"; b.addEventListener("click", function () { ask(q); }); box.appendChild(b); });
    log.appendChild(box); log.scrollTop = log.scrollHeight;
  }
  function post(url, q) {
    var data = new FormData(form); data.set("q", q);
    return fetch(url, { method: "POST", body: data, credentials: "same-origin" }).then(function (r) {
      return r.json().catch(function () { return { error: "Your session has ended. Reload the page and sign in again." }; });
    });
  }
  function ask(q) {
    q = q.trim(); if (!q || busy) return;
    busy = true; chips([]); bubble("me", q); input.value = "";
    var wait = bubble("bot", "Checking the school records...");
    post(chat.dataset.url, q).then(function (d) {
      wait.textContent = d.text || d.error;
      (d.links || []).forEach(function (l) { var a = el("a", "", l.label); a.href = l.url; wait.appendChild(a); });
      if (d.forward) {
        var b = el("button", "btn btn-sm", "Send this to the school office"); b.type = "button";
        b.addEventListener("click", function () {
          b.disabled = true;
          post(chat.dataset.forward, q).then(function (r) { b.remove(); bubble("bot", r.text || r.error); })
            .catch(function () { b.disabled = false; bubble("bot", "Not sent. Check your connection and try again."); });
        });
        wait.appendChild(b);
      }
      chips(d.suggestions);
      log.scrollTop = log.scrollHeight;
    }).catch(function () { wait.textContent = "No connection to the school server. Check your internet and try again."; })
      .then(function () { busy = false; });
  }
  function open() {
    chat.hidden = false; opener.hidden = true; input.focus();
    if (loaded) return Promise.resolve();
    loaded = true;
    var before = chat.dataset.history ? fetch(chat.dataset.history).then(function (r) { return r.json(); }).then(function (d) {
      d.messages.forEach(function (m) { bubble("me", m.q); bubble("bot", m.a); });
    }).catch(function () {}) : Promise.resolve();
    return before.then(function () { bubble("bot", chat.dataset.hello); chips(JSON.parse($("chatStart").textContent)); });
  }
  function close() { chat.hidden = true; opener.hidden = false; opener.focus(); }
  opener.addEventListener("click", open);
  $("chatClose").addEventListener("click", close);
  chat.addEventListener("keydown", function (e) { if (e.key === "Escape") close(); });
  form.addEventListener("submit", function (e) { e.preventDefault(); ask(input.value); });
  document.querySelectorAll("[data-ask]").forEach(function (b) {
    b.addEventListener("click", function () { open().then(function () { ask(b.dataset.ask); }); });
  });
})();
