/* The calendar's one script. It shows times in the visitor's own zone (each event's own zone beside it), adds the
   month view, the tag filter, the search field and the copy button, and remembers one thing: the view last chosen, under
   <prefix>view, unless the browser sends Global Privacy Control. It fetches nothing. Without it, the page is whole. */
(function () {
  "use strict";
  var node = document.getElementById("cal-data");
  if (!node) return;
  var data = JSON.parse(node.textContent);
  var KEY = data.prefix + "view";
  var gpc = navigator.globalPrivacyControl === true;
  var lang = document.documentElement.lang || undefined;
  var zone = "";
  try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) {}

  function keep(v) { if (gpc) return; try { localStorage.setItem(KEY, v); } catch (e) {} }
  function kept() { if (gpc) return null; try { return localStorage.getItem(KEY); } catch (e) { return null; } }
  function forget() { try { localStorage.removeItem(KEY); } catch (e) {} }
  function city(tz) { return (tz || "").split("/").pop().replace(/_/g, " "); }
  function el(tag, attrs, text) {
    var n = document.createElement(tag);
    if (attrs) for (var k in attrs) { if (attrs[k] !== null && attrs[k] !== undefined) n.setAttribute(k, attrs[k]); }
    if (text !== undefined) n.textContent = text;
    return n;
  }
  var fmtTime = new Intl.DateTimeFormat(lang, { hour: "numeric", minute: "2-digit" });
  var fmtDay = new Intl.DateTimeFormat(lang, { weekday: "long", day: "numeric", month: "long" });
  var fmtLong = new Intl.DateTimeFormat(lang, { weekday: "long", day: "numeric", month: "long", year: "numeric", hour: "numeric", minute: "2-digit" });
  var fmtMonth = new Intl.DateTimeFormat(lang, { month: "long", year: "numeric" });
  var ownFmt = {};
  function inZone(ms, tz, long) {
    var k = tz + (long ? "L" : "");
    if (!ownFmt[k]) {
      try { ownFmt[k] = new Intl.DateTimeFormat(lang, long ? { weekday: "short", hour: "numeric", minute: "2-digit", timeZone: tz } : { hour: "numeric", minute: "2-digit", timeZone: tz }); }
      catch (e) { ownFmt[k] = null; }
    }
    return ownFmt[k] ? ownFmt[k].format(new Date(ms)) : "";
  }

  /* Every <time data-ms> on the page, in the visitor's zone, with the event's own beside it when it differs. */
  function localise(root) {
    var times = (root || document).querySelectorAll("time[data-ms]");
    for (var i = 0; i < times.length; i++) {
      var t = times[i], s = +t.getAttribute("data-ms"), e = +t.getAttribute("data-end"), tz = t.getAttribute("data-tz");
      var long = t.classList.contains("cal-long");
      var mine = long ? fmtLong.format(new Date(s)) + "–" + fmtTime.format(new Date(e)) : fmtTime.format(new Date(s)) + "–" + fmtTime.format(new Date(e));
      t.textContent = mine;
      var own = t.nextElementSibling;
      if (own && own.classList.contains("cal-own")) {
        var theirs = inZone(s, tz, long), here = inZone(s, zone, long);
        if (tz && zone && tz !== zone && theirs !== here) {
          own.textContent = theirs + " " + city(tz);
          own.hidden = false;
        } else {
          own.hidden = true;
        }
      }
    }
    var notes = document.querySelectorAll("[data-zone-note]");
    for (var j = 0; j < notes.length; j++) notes[j].textContent = zone ? "Times in your time zone, " + city(zone) + " (" + zone + ")." : "";
  }

  /* The event page needs no more than that. */
  if (!data.events.length) { localise(document); wireRemembers(); return; }

  var events = {};
  data.events.forEach(function (e) { events[e.uid] = e; });
  var occ = data.occ;
  var W = data.words;
  var state = { view: kept() === "month" ? "month" : "list", tag: "", days: 14, shownDays: 14, month: null, picked: null, q: "" };
  var list = document.getElementById("cal-list");
  var month = document.getElementById("cal-month");
  var status = document.getElementById("cal-status");
  var more = document.getElementById("cal-more");
  var zoneLine = document.getElementById("cal-zone");
  if (zoneLine && zone) zoneLine.textContent = "Times are shown in your time zone, " + city(zone) + ". Where an event keeps another zone, its own time is beside it.";

  /* Find a gathering: every word typed must appear in the gathering's title, description, place, tags or home.
     Capitals and accents do not count. What is typed is never kept or sent anywhere. */
  function fold(s) {
    s = String(s || "").toLowerCase().replace(/[\u2018\u2019]/g, "'");
    return s.normalize ? s.normalize("NFD").replace(/[\u0300-\u036f]/g, "") : s;
  }
  var hay = {}, terms = [];
  data.events.forEach(function (e) { hay[e.uid] = fold([e.title, e.summary, e.where, (e.tags || []).join(" "), e.home || ""].join(" \n ")); });
  function wanted(e) {
    for (var i = 0; i < terms.length; i++) if (hay[e.uid].indexOf(terms[i]) < 0) return false;
    return true;
  }
  function tagOk(e) { return !state.tag || e.tags.indexOf(state.tag) >= 0; }
  var upcoming = {}, startedAt = Date.now();
  occ.forEach(function (o) { if (o.e >= startedAt) upcoming[o.u] = true; });
  var total = Object.keys(upcoming).length;

  function matches(o) {
    var e = events[o.u];
    return e && tagOk(e) && wanted(e);
  }
  function dayKey(o) {
    if (o.d) return +o.d.replace(/-/g, "");  // an all-day event keeps its own date, wherever the visitor is
    var d = new Date(o.s);
    return d.getFullYear() * 10000 + (d.getMonth() + 1) * 100 + d.getDate();
  }
  function keyDate(k) { return new Date(Math.floor(k / 10000), Math.floor(k / 100) % 100 - 1, k % 100); }

  function item(o) {
    var e = events[o.u];
    var li = el("li", { "class": "cal-item", "data-uid": e.uid });
    var when = el("div", { "class": "cal-when" });
    if (e.allDay) {
      when.appendChild(el("span", { "class": "cal-time" }, W.all_day));
    } else {
      when.appendChild(el("time", { "class": "cal-time", datetime: new Date(o.s).toISOString(), "data-ms": o.s, "data-end": o.e, "data-tz": e.tz }));
      when.appendChild(el("span", { "class": "cal-own", hidden: "" }));
    }
    li.appendChild(when);
    var what = el("div", { "class": "cal-what" });
    var h = el("h4", { "class": "cal-title" });
    h.appendChild(el("a", { href: e.url || "e/" + e.uid + "/" }, e.title));
    if (e.status !== "confirmed") { h.appendChild(document.createTextNode(" ")); h.appendChild(el("span", { "class": "cal-flag" }, e.status)); }
    what.appendChild(h);
    what.appendChild(el("p", { "class": "cal-where" }, (e.home ? e.home + " · " : "") + e.where));
    what.appendChild(el("p", { "class": "cal-sum" }, e.summary));
    var meta = el("p", { "class": "cal-meta" });
    e.tags.forEach(function (t) { meta.appendChild(el("span", { "class": "cal-tag" }, t)); });
    what.appendChild(meta);
    var acts = el("p", { "class": "cal-acts" });
    if (e.join) {  // a public meeting's own link, and the page that publishes it
      var j = el("a", { href: e.join, rel: "noopener" });
      j.appendChild(el("strong", null, W.join));
      acts.appendChild(j); acts.appendChild(document.createTextNode(" "));
      acts.appendChild(el("a", { href: e.joinSource, rel: "noopener" }, e.joinFrom)); acts.appendChild(document.createTextNode(" "));
    }
    if (e.google) { acts.appendChild(el("a", { href: e.google, rel: "noopener" }, W.google)); acts.appendChild(document.createTextNode(" ")); }
    acts.appendChild(el("a", { href: e.ics || "ics/" + e.uid + ".ics", download: "" }, W.add));
    if (e.ticket) { acts.appendChild(document.createTextNode(" ")); acts.appendChild(el("a", { href: e.ticket, rel: "noopener" }, W.tickets)); }
    what.appendChild(acts);
    li.appendChild(what);
    return li;
  }

  function renderList() {
    var now = Date.now(), days = state.days;
    if (terms.length) {
      /* While searching, reach far enough ahead to show the next matching date, two weeks at a time. */
      var first = null;
      occ.forEach(function (o) { if (o.e >= now && matches(o) && (!first || o.s < first.s)) first = o; });
      if (first && first.s >= now + days * 864e5) days = (Math.floor((first.s - now) / (14 * 864e5)) + 1) * 14;
    }
    state.shownDays = days;
    var until = now + days * 864e5;
    var shown = occ.filter(function (o) { return o.e >= now && o.s < until && matches(o); });
    var frag = document.createDocumentFragment(), last = null, ul = null;
    shown.forEach(function (o) {
      var k = dayKey(o);
      if (k !== last) {
        frag.appendChild(el("h3", { "class": "cal-day" }, fmtDay.format(keyDate(k))));
        ul = el("ul", { "class": "cal-items" });
        frag.appendChild(ul);
        last = k;
      }
      ul.appendChild(item(o));
    });
    list.textContent = "";
    if (!shown.length) list.appendChild(el("p", { "class": "cal-empty" }, terms.length ? noMatch() : W.nothing));
    list.appendChild(frag);
    localise(list);
    var later = occ.some(function (o) { return o.s >= until && matches(o); });
    more.hidden = !later;
    if (!report(shown.length, "in the next " + days + " days"))
      say(shown.length + (shown.length === 1 ? " gathering" : " gatherings") + " in the next " + state.days + " days" + (state.tag ? ", tagged " + state.tag : "") + ".");
  }

  function renderMonth() {
    var now = new Date();
    if (!state.month) state.month = new Date(now.getFullYear(), now.getMonth(), 1);
    var m0 = state.month, y = m0.getFullYear(), m = m0.getMonth();
    var first = new Date(y, m, 1), daysIn = new Date(y, m + 1, 0).getDate();
    var lead = (first.getDay() + 6) % 7;  // weeks start on Monday
    var byDay = {};
    occ.forEach(function (o) {
      if (!matches(o)) return;
      var k = dayKey(o);
      if (Math.floor(k / 100) !== y * 100 + m + 1) return;
      (byDay[k] = byDay[k] || []).push(o);
    });
    month.textContent = "";
    var bar = el("div", { "class": "cal-month-bar" });
    var prev = el("button", { type: "button", "class": "cal-btn", "aria-label": "Previous month" }, "←");
    var next = el("button", { type: "button", "class": "cal-btn", "aria-label": "Next month" }, "→");
    var title = el("h3", { "class": "cal-month-title", id: "cal-month-title" }, fmtMonth.format(first));
    prev.onclick = function () { state.month = new Date(y, m - 1, 1); state.picked = null; renderMonth(); prev.focus(); };
    next.onclick = function () { state.month = new Date(y, m + 1, 1); state.picked = null; renderMonth(); month.querySelector(".cal-month-bar .cal-btn:last-child").focus(); };
    bar.appendChild(prev); bar.appendChild(title); bar.appendChild(next);
    month.appendChild(bar);
    var heads = el("ol", { "class": "cal-grid cal-grid-head", "aria-hidden": "true" });
    ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].forEach(function (d) { heads.appendChild(el("li", null, d)); });
    month.appendChild(heads);
    var grid = el("ol", { "class": "cal-grid", "aria-labelledby": "cal-month-title" });
    for (var i = 0; i < lead; i++) grid.appendChild(el("li", { "class": "cal-cell cal-pad", "aria-hidden": "true" }));
    var today = now.getFullYear() * 10000 + (now.getMonth() + 1) * 100 + now.getDate();
    var total = 0;
    for (var d = 1; d <= daysIn; d++) {
      var k = y * 10000 + (m + 1) * 100 + d, os = byDay[k] || [];
      total += os.length;
      var cell = el("li", { "class": "cal-cell" + (k === today ? " cal-today" : "") + (os.length ? " cal-has" : "") });
      var label = fmtDay.format(keyDate(k)) + (os.length ? ", " + os.length + (os.length === 1 ? " gathering" : " gatherings") : ", nothing");
      var b = el("button", { type: "button", "class": "cal-daybtn", "aria-label": label, "aria-pressed": state.picked === k ? "true" : "false", "data-k": k }, String(d));
      if (!os.length) b.disabled = true;
      b.onclick = (function (kk) { return function () { state.picked = kk; renderMonth(); var p = month.querySelector('[data-k="' + kk + '"]'); if (p) p.focus(); }; })(k);
      cell.appendChild(b);
      if (os.length) {
        var t = el("ul", { "class": "cal-cell-list", "aria-hidden": "true" });
        os.slice(0, 3).forEach(function (o) { t.appendChild(el("li", null, events[o.u].title)); });
        if (os.length > 3) t.appendChild(el("li", { "class": "cal-cell-more" }, "+" + (os.length - 3)));
        cell.appendChild(t);
        cell.appendChild(el("span", { "class": "cal-dots", "aria-hidden": "true" }, os.length > 9 ? "9+" : String(os.length)));
      }
      grid.appendChild(cell);
    }
    month.appendChild(grid);
    var detail = el("div", { "class": "cal-day-detail" });
    var pick = state.picked && byDay[state.picked] ? state.picked : null;
    if (!pick) {
      var keys = Object.keys(byDay).map(Number).sort();
      pick = keys.filter(function (k) { return k >= today; })[0] || keys[0] || null;
    }
    if (pick) {
      detail.appendChild(el("h3", { "class": "cal-day" }, fmtDay.format(keyDate(pick))));
      var ul = el("ul", { "class": "cal-items" });
      byDay[pick].forEach(function (o) { ul.appendChild(item(o)); });
      detail.appendChild(ul);
    } else {
      detail.appendChild(el("p", { "class": "cal-empty" }, terms.length ? noMatch() : W.nothing));
    }
    month.appendChild(detail);
    localise(detail);
    more.hidden = true;
    if (!report(total, "in " + fmtMonth.format(first)))
      say(total + (total === 1 ? " gathering" : " gatherings") + " in " + fmtMonth.format(first) + (state.tag ? ", tagged " + state.tag : "") + ".");
  }

  /* While searching, the line under the field says how many gatherings match, and the status line stays quiet, so a
     screen reader hears one sentence, once typing pauses. Returns false when nothing is being searched. */
  var findCount = document.getElementById("cal-find-count"), findTimer = null;
  function tagLabel() {
    var b = document.querySelector('.cal-tags button[aria-pressed="true"]');
    return b ? b.textContent : state.tag;
  }
  function noMatch() { return "Nothing matches \u201c" + state.q + "\u201d" + (state.tag ? " under " + tagLabel() : "") + ". Try fewer words, or clear the search."; }
  function report(dates, span) {
    clearTimeout(findTimer);
    if (!terms.length || !findCount) { if (findCount) findCount.textContent = ""; return false; }
    say("");
    var n = 0;
    data.events.forEach(function (e) { if (upcoming[e.uid] && tagOk(e) && wanted(e)) n++; });
    var text = n + " of " + total + (total === 1 ? " gathering" : " gatherings") + (n === 1 ? " matches" : " match") + " \u201c" + state.q + "\u201d" +
      (state.tag ? " under " + tagLabel() : "") + (n ? ": " + dates + (dates === 1 ? " date " : " dates ") + span : "") + ".";
    findTimer = setTimeout(function () { findCount.textContent = text; }, 250);
    return true;
  }
  /* In the month view, a search that finds nothing in the month shown turns to the month of the next match. */
  function jumpMonth() {
    if (!terms.length) return;
    var now = new Date(), nowMs = now.getTime(), here = false, next = null;
    if (!state.month) state.month = new Date(now.getFullYear(), now.getMonth(), 1);
    var ym = state.month.getFullYear() * 100 + state.month.getMonth() + 1;
    occ.forEach(function (o) {
      if (!matches(o)) return;
      if (Math.floor(dayKey(o) / 100) === ym) here = true;
      if (o.e >= nowMs && (!next || o.s < next.s)) next = o;
    });
    if (!here && next) { var k = dayKey(next); state.month = new Date(Math.floor(k / 10000), Math.floor(k / 100) % 100 - 1, 1); }
  }

  var sayTimer = null;
  function say(text) { clearTimeout(sayTimer); sayTimer = setTimeout(function () { status.textContent = text; }, 150); }

  function render() {
    list.hidden = state.view !== "list";
    month.hidden = state.view !== "month";
    if (state.view === "list") renderList(); else { jumpMonth(); renderMonth(); }
  }

  function press(group, attr, value) {
    var bs = document.querySelectorAll(group + " button");
    for (var i = 0; i < bs.length; i++) bs[i].setAttribute("aria-pressed", bs[i].getAttribute(attr) === value ? "true" : "false");
  }

  var views = document.querySelector(".cal-views"), tags = document.querySelector(".cal-tags");
  views.hidden = false;
  if (tags.querySelectorAll("button").length > 1) tags.hidden = false;
  views.addEventListener("click", function (ev) {
    var b = ev.target.closest("button[data-view]");
    if (!b) return;
    state.view = b.getAttribute("data-view");
    press(".cal-views", "data-view", state.view);
    keep(state.view);
    render();
  });
  tags.addEventListener("click", function (ev) {
    var b = ev.target.closest("button[data-tag]");
    if (!b) return;
    state.tag = b.getAttribute("data-tag");
    press(".cal-tags", "data-tag", state.tag);
    state.picked = null;
    render();
  });
  more.addEventListener("click", function () { state.days = state.shownDays + 14; renderList(); });
  press(".cal-views", "data-view", state.view);

  var findBox = document.querySelector(".cal-find"), findInput = document.getElementById("cal-find"),
    findClear = document.querySelector(".cal-find-clear");
  function setQuery(v) {
    state.q = v.replace(/\s+/g, " ").trim();
    terms = fold(state.q).split(" ").filter(Boolean);
    if (findClear) findClear.hidden = !v;
  }
  if (findBox && findInput) {
    findBox.hidden = false;
    var asked = "";
    try { asked = new URLSearchParams(location.search).get("q") || ""; } catch (e) {}  // a link may ask for a search; it is never written back
    if (asked && !findInput.value) findInput.value = asked.slice(0, 200);
    setQuery(findInput.value);
    findInput.addEventListener("input", function () { setQuery(findInput.value); state.picked = null; render(); });
    findInput.addEventListener("keydown", function (ev) {
      if ((ev.key === "Escape" || ev.key === "Esc") && findInput.value) { ev.preventDefault(); findInput.value = ""; setQuery(""); state.picked = null; render(); }
    });
    if (findClear) findClear.addEventListener("click", function () { findInput.value = ""; setQuery(""); state.picked = null; render(); findInput.focus(); });
  }

  var copy = document.querySelector("[data-copy]"), copied = document.querySelector(".cal-copied");
  if (copy && navigator.clipboard) {
    copy.hidden = false;
    copy.addEventListener("click", function () {
      navigator.clipboard.writeText(copy.getAttribute("data-copy")).then(function () { copied.textContent = "Address copied."; },
        function () { var i = document.getElementById("cal-addr"); i.focus(); i.select(); copied.textContent = "Selected: copy it with your keyboard."; });
    });
  }
  render();
  wireRemembers();

  function wireRemembers() {
    var gpcLine = document.querySelector(".cal-gpc"), btn = document.querySelector("[data-forget]"), said = document.querySelector("[data-forget-status]");
    if (gpc && gpcLine) gpcLine.hidden = false;
    if (btn && !gpc) {
      btn.hidden = false;
      btn.addEventListener("click", function () { forget(); said.textContent = "Forgotten. Nothing is kept now, until you choose a view again."; });
    }
  }
})();
