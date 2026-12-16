(() => {
  const TZ = "America/Chicago";
  const KIND_LABELS = {
    seminar: "Seminars & talks", defense: "Defenses", workshop: "Workshops & training",
    competition: "Competitions", showcase: "Showcases & conferences", career: "Career",
    "info session": "Info sessions", event: "Other",
  };
  const state = { when: "upcoming", q: "", kinds: new Set(), topics: new Set(), events: [] };
  const $ = (id) => document.getElementById(id);

  const fmtDay = new Intl.DateTimeFormat("en-US", { timeZone: TZ, weekday: "long", month: "long", day: "numeric", year: "numeric" });
  const fmtTime = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "numeric", minute: "2-digit" });
  const dayKey = (d) => d.toLocaleDateString("en-CA", { timeZone: TZ });

  function el(tag, attrs = {}, ...children) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v; else n.setAttribute(k, v);
    }
    for (const c of children.flat()) if (c != null && c !== false) n.append(c);
    return n;
  }

  function ago(iso) {
    const mins = Math.round((Date.now() - new Date(iso)) / 60000);
    if (mins < 60) return `${mins} min ago`;
    const h = Math.round(mins / 60);
    return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
  }

  function gcalLink(e) {
    const z = (d) => d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
    const start = new Date(e.start);
    const end = e.end ? new Date(e.end) : new Date(start.getTime() + 3600e3);
    const p = new URLSearchParams({
      action: "TEMPLATE", text: e.title, dates: `${z(start)}/${z(end)}`,
      location: e.location || "", details: `${e.url}\n\n${(e.description || "").slice(0, 800)}`,
    });
    return `https://calendar.google.com/calendar/render?${p}`;
  }

  function inRange(e) {
    const end = new Date(e.end || e.start).getTime();
    const cutoff = Date.now() - 3600e3;
    return state.when === "upcoming" ? end >= cutoff : end < cutoff;
  }

  function matches(e) {
    if (!inRange(e)) return false;
    if (state.kinds.size && !state.kinds.has(e.kind)) return false;
    if (state.topics.size && !e.topics.some((t) => state.topics.has(t))) return false;
    if (state.q) {
      const hay = `${e.title} ${e.speaker || ""} ${e.unit} ${e.location} ${e.description}`.toLowerCase();
      if (!state.q.split(/\s+/).every((w) => hay.includes(w))) return false;
    }
    return true;
  }

  function renderChips(container, values, selected, label) {
    container.replaceChildren(...values.map(([v, n]) => {
      const b = el("button", { type: "button", class: "chip", "aria-pressed": String(selected.has(v)) },
        label(v), el("span", { class: "n" }, String(n)));
      b.addEventListener("click", () => {
        selected.has(v) ? selected.delete(v) : selected.add(v);
        render();
      });
      return b;
    }));
  }

  function counts(list, key) {
    const m = new Map();
    for (const e of list) for (const v of [].concat(e[key])) m.set(v, (m.get(v) || 0) + 1);
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }

  function card(e) {
    const start = new Date(e.start);
    const isNew = e.first_seen && Date.now() - new Date(e.first_seen) < 7 * 864e5 && start > Date.now();
    const timeCell = e.all_day
      ? el("div", { class: "time" }, "All day")
      : el("div", { class: "time" }, fmtTime.format(start), e.end ? el("small", {}, `to ${fmtTime.format(new Date(e.end))}`) : null);
    return el("article", { class: "event" },
      timeCell,
      el("div", {},
        el("h3", {}, e.url ? el("a", { href: e.url, target: "_blank", rel: "noopener" }, e.title) : e.title),
        e.speaker ? el("div", { class: "speaker" }, e.speaker, e.affiliation ? el("span", {}, ` · ${e.affiliation}`) : null) : null,
        el("div", { class: "meta" }, [e.unit, e.location].filter(Boolean).join(" · ")),
        el("div", { class: "badges" },
          el("span", { class: "badge kind" }, (KIND_LABELS[e.kind] || e.kind).replace(/ &.*| \(.*/, "")),
          e.topics.map((t) => el("span", { class: "badge" }, t)),
          isNew ? el("span", { class: "badge new" }, "New") : null),
        e.description ? el("details", {}, el("summary", {}, "Details"), el("p", {}, e.description)) : null,
        state.when === "upcoming"
          ? el("div", { class: "actions" }, el("a", { href: gcalLink(e), target: "_blank", rel: "noopener" }, "Add to Google Calendar"))
          : null));
  }

  function render() {
    const visible = state.events.filter(inRange);
    renderChips($("kinds"), counts(visible, "kind"), state.kinds, (k) => KIND_LABELS[k] || k);
    renderChips($("topics"), counts(visible, "topics"), state.topics, (t) => t);

    let list = state.events.filter(matches);
    if (state.when === "past") list = list.reverse();
    $("count").textContent = `${list.length} ${list.length === 1 ? "event" : "events"}`;

    const out = [];
    let last = "";
    for (const e of list) {
      const k = dayKey(new Date(e.start));
      if (k !== last) { out.push(el("h2", { class: "day" }, fmtDay.format(new Date(e.start)))); last = k; }
      out.push(card(e));
    }
    if (!out.length) out.push(el("p", { class: "empty" }, "No events match these filters."));
    $("list").replaceChildren(...out);
  }

  document.querySelectorAll(".segmented button").forEach((b) =>
    b.addEventListener("click", () => {
      state.when = b.dataset.when;
      document.querySelectorAll(".segmented button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      render();
    }));
  let t;
  $("q").addEventListener("input", (ev) => {
    clearTimeout(t);
    t = setTimeout(() => { state.q = ev.target.value.trim().toLowerCase(); render(); }, 120);
  });

  const ics = new URL("data/events.ics", location.href);
  $("webcal").href = ics.href.replace(/^https?:/, "webcal:");

  fetch("data/events.json", { cache: "no-cache" })
    .then((r) => r.json())
    .then((data) => {
      state.events = data.events;
      $("updated").textContent = `Updated ${ago(data.generated)}`;
      if (data.repo_url) {
        $("suggest").replaceChildren(" Missing something? ",
          el("a", { href: `${data.repo_url}/issues/new?template=event.yml` }, "Suggest an event"), ".");
      }
      render();
    })
    .catch(() => { $("list").replaceChildren(el("p", { class: "empty" }, "Could not load events.")); });
})();
