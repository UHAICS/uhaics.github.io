(() => {
  const ISSUE = "https://github.com/UHAICS/uhaics.github.io/issues/new?template=profile.yml";
  const $ = (id) => document.getElementById(id);
  const fold = (s) => s.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const state = { q: "", groups: new Set(), people: [] };

  function el(tag, attrs = {}, ...children) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === "class") n.className = v; else n.setAttribute(k, v);
    }
    for (const c of children.flat()) if (c != null && c !== false) n.append(c);
    return n;
  }

  // Every word must start a word in the profile: "ai" finds "AI", not "training".
  function matches(p) {
    if (state.groups.size && !p.groups.some((g) => state.groups.has(g))) return false;
    return state.q.split(/[^\p{L}\p{N}]+/u).every((w) => p.hay.includes(` ${w}`));
  }

  const authors = (a) => a.length > 12 ? `${a.slice(0, 10).join(", ")} and ${a.length - 10} more` : a.join(", ");

  function card(p) {
    return el("article", { class: "person", id: p.id },
      el("h2", {}, el("a", { href: `#${p.id}` }, p.name)),
      el("p", { class: "summary" }, p.summary),
      p.topics.length ? el("details", {}, el("summary", {}, `Research topics (${p.topics.length})`),
        el("ul", {}, p.topics.map((t) => el("li", {}, t)))) : null,
      p.papers.length ? el("details", {}, el("summary", {}, "Latest papers"),
        el("ul", { class: "papers" }, p.papers.map((x) => el("li", {},
          el("a", { href: x.url, target: "_blank", rel: "noopener" }, x.title),
          el("div", { class: "meta" }, `${authors(x.authors)} · ${x.venue}, ${x.year}`))))) : null,
      el("div", { class: "badges" }, p.groups.map((g) => el("span", { class: "badge" }, g))),
      el("div", { class: "actions" },
        el("a", { href: p.url, target: "_blank", rel: "noopener" }, p.url.endsWith(".php") ? "UH page" : "UH directory"),
        p.scholar ? [" · ", el("a", { href: p.scholar, target: "_blank", rel: "noopener" }, "Google Scholar")] : null,
        " · ", el("a", { href: `${ISSUE}&name=${encodeURIComponent(p.name)}`, "aria-label": `Suggest a correction to the profile of ${p.name}` }, "Suggest a correction")));
  }

  function renderChips() {
    const n = new Map();
    for (const p of state.people) for (const g of p.groups) n.set(g, (n.get(g) || 0) + 1);
    $("groups").replaceChildren(...[...n].sort((a, b) => b[1] - a[1]).map(([g, count]) => {
      const b = el("button", { type: "button", class: "chip", "aria-pressed": "false" }, g, el("span", { class: "n" }, String(count)));
      b.addEventListener("click", () => {
        state.groups.has(g) ? state.groups.delete(g) : state.groups.add(g);
        b.setAttribute("aria-pressed", String(state.groups.has(g)));
        render();
      });
      return b;
    }));
  }

  function render() {
    const list = state.people.filter(matches);
    $("count").textContent = `${list.length} ${list.length === 1 ? "person" : "people"}`;
    $("list").replaceChildren(...(list.length ? list.map(card) : [el("p", { class: "empty" }, "Nobody matches this search.")]));
  }

  let t;
  $("q").addEventListener("input", (ev) => {
    clearTimeout(t);
    t = setTimeout(() => { state.q = fold(ev.target.value.trim()); render(); }, 120);
  });

  // The filter bar sticks to the top and wraps to more lines on phones: keep linked cards below it.
  const bar = document.querySelector(".controls");
  const clearBar = () => { document.documentElement.style.scrollPaddingTop = `${bar.offsetHeight + 8}px`; };
  new ResizeObserver(clearBar).observe(bar);

  fetch("data/people.json", { cache: "no-cache" })
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then((data) => {
      state.people = data.people.map((p) => ({
        ...p,
        hay: ` ${fold([p.name, p.summary, ...p.groups, ...p.topics, ...p.keywords, ...p.papers.map((x) => x.title)].join(" ")).replace(/[^\p{L}\p{N}]+/gu, " ")}`,
      }));
      $("updated").textContent = `Profiles generated ${new Date(`${data.generated}T12:00:00`).toLocaleDateString("en-US", { dateStyle: "long" })}`;
      renderChips();
      render();
      // Cards exist only now, so a link to people.html#name has to be followed by hand.
      clearBar();
      if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    })
    .catch(() => { $("list").replaceChildren(el("p", { class: "empty" }, "Could not load profiles.")); });
})();
