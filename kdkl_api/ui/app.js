(() => {
  "use strict";

  const examples = {
    "stranger-things": {
      id: "tmdb:tv:66732",
      title: "Stranger Things",
      kind: "Série",
      detail: "Temporada 1 · Episódio 1",
      query: "?season=1&episode=1",
      tabTitle: "Player KDKL — Stranger Things",
    },
    "fight-club": {
      id: "tmdb:movie:550",
      title: "Clube da Luta",
      kind: "Filme",
      detail: "Fight Club · 1999",
      query: "",
      tabTitle: "Player KDKL — Clube da Luta",
    },
  };

  const tabs = Array.from(document.querySelectorAll("[data-tab]"));
  const panels = {
    player: document.getElementById("panel-player"),
    docs: document.getElementById("panel-docs"),
  };
  const cards = Array.from(document.querySelectorAll("[data-example]") );
  const playerFrame = document.getElementById("player-frame");
  const currentTitle = document.getElementById("current-title");
  const currentMeta = document.getElementById("current-meta");
  const currentId = document.getElementById("current-id");
  const embedCode = document.getElementById("embed-code");
  const copyLabel = document.getElementById("copy-label");
  let selectedKey = "stranger-things";

  function embedPath(example, refresh = false) {
    let path = `/embed/${encodeURIComponent(example.id)}${example.query}`;
    if (refresh) path += `${example.query ? "&" : "?"}_reload=${Date.now()}`;
    return path;
  }

  function snippetFor(example, absolute = false) {
    const src = absolute ? `${window.location.origin}${embedPath(example)}` : embedPath(example);
    return `<iframe src="${src}" width="100%" height="560" loading="lazy" allow="autoplay; fullscreen; picture-in-picture; encrypted-media" allowfullscreen referrerpolicy="strict-origin-when-cross-origin" title="KDKL player"></iframe>`;
  }

  function selectExample(key, reload = true) {
    const example = examples[key];
    if (!example) return;
    selectedKey = key;

    for (const card of cards) {
      const active = card.dataset.example === key;
      card.classList.toggle("is-selected", active);
      card.setAttribute("aria-pressed", String(active));
    }

    currentTitle.textContent = example.title;
    currentMeta.textContent = `${example.kind} · ${example.detail}`;
    currentId.textContent = example.id;
    playerFrame.title = example.tabTitle;
    embedCode.textContent = snippetFor(example);
    if (reload) playerFrame.src = embedPath(example);
  }

  function activateTab(key, updateHash = true) {
    if (!panels[key]) return;
    for (const tab of tabs) {
      const active = tab.dataset.tab === key;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
    }
    for (const [name, panel] of Object.entries(panels)) panel.hidden = name !== key;
    if (key === "player" && !playerFrame.hasAttribute("src")) {
      playerFrame.src = embedPath(examples[selectedKey]);
    }
    if (updateHash) history.replaceState(null, "", key === "docs" ? "#docs" : "#player");
  }

  async function copyText(value, button, idleLabel) {
    const label = button.querySelector("span:last-child");
    try {
      await navigator.clipboard.writeText(value);
    } catch (_error) {
      const temporary = document.createElement("textarea");
      temporary.value = value;
      temporary.setAttribute("readonly", "");
      temporary.className = "copy-fallback";
      document.body.appendChild(temporary);
      temporary.select();
      document.execCommand("copy");
      temporary.remove();
    }
    if (label) label.textContent = "Copiado!";
    window.setTimeout(() => {
      if (label) label.textContent = idleLabel;
    }, 1800);
  }

  for (const tab of tabs) {
    tab.addEventListener("click", () => activateTab(tab.dataset.tab));
  }
  for (const button of document.querySelectorAll("[data-open-tab]")) {
    button.addEventListener("click", () => activateTab(button.dataset.openTab));
  }
  for (const card of cards) {
    card.addEventListener("click", () => selectExample(card.dataset.example));
  }
  for (const button of document.querySelectorAll("[data-load-example]")) {
    button.addEventListener("click", () => {
      selectExample(button.dataset.loadExample);
      activateTab("player");
    });
  }

  const reloadButton = document.getElementById("reload-player");
  reloadButton.addEventListener("click", () => {
    playerFrame.src = embedPath(examples[selectedKey], true);
  });

  const copyButton = document.getElementById("copy-embed");
  copyButton.addEventListener("click", () => {
    copyText(snippetFor(examples[selectedKey], true), copyButton, "Copiar embed");
  });

  const docsCopyButton = document.getElementById("copy-doc-embed");
  docsCopyButton.addEventListener("click", () => {
    const strangerThings = examples["stranger-things"];
    copyText(snippetFor(strangerThings, true), docsCopyButton, "Copiar exemplo");
  });

  const status = document.getElementById("api-status");
  fetch("/api/v1/health", { cache: "no-store", credentials: "same-origin" })
    .then((response) => {
      if (!response.ok) throw new Error("API indisponível");
      return response.json();
    })
    .then((data) => {
      status.dataset.state = "online";
      status.querySelector(".status-label").textContent = `API online · v${data.version || ""}`;
    })
    .catch(() => {
      status.dataset.state = "offline";
      status.querySelector(".status-label").textContent = "API indisponível";
    });

  selectExample("stranger-things", false);
  if (window.location.hash === "#docs" || window.location.pathname === "/docs") {
    activateTab("docs", false);
  } else {
    activateTab("player", false);
  }

  window.addEventListener("keydown", (event) => {
    if (event.altKey && event.key === "1") activateTab("player");
    if (event.altKey && event.key === "2") activateTab("docs");
  });
})();
