(() => {
  "use strict";

  const examples = {
    "stranger-things": {
      id: "tmdb:tv:66732",
      title: "Stranger Things",
      kind: "Série",
      detail: "Temporada 1 · Episódio 1",
      playerPath: "/embed/series/66732?season=1&episode=1",
      tabTitle: "Player KDKL — Stranger Things",
    },
    "fight-club": {
      id: "tmdb:movie:550",
      title: "Clube da Luta",
      kind: "Filme",
      detail: "Fight Club · 1999",
      playerPath: "/embed/movie/550",
      tabTitle: "Player KDKL — Clube da Luta",
    },
  };

  const tabs = Array.from(document.querySelectorAll("[data-tab]"));
  const panels = {
    player: document.getElementById("panel-player"),
    docs: document.getElementById("panel-docs"),
  };
  const exampleButtons = Array.from(document.querySelectorAll("[data-example]"));
  const playerFrame = document.getElementById("player-frame");
  const currentTitle = document.getElementById("current-title");
  const currentMeta = document.getElementById("current-meta");
  const currentId = document.getElementById("current-id");
  const embedCode = document.getElementById("embed-code");
  let selectedKey = "stranger-things";

  function absoluteEmbedUrl(example, refresh = false) {
    const url = new URL(example.playerPath, window.location.origin);
    if (refresh) url.searchParams.set("_reload", String(Date.now()));
    return url.toString();
  }

  function escapeAttribute(value) {
    return String(value).replace(/&/g, "&amp;").replace(/\"/g, "&quot;").replace(/</g, "&lt;");
  }

  function snippetFor(example, absolute = false) {
    const source = absolute ? absoluteEmbedUrl(example) : example.playerPath;
    return `<iframe src="${escapeAttribute(source)}" width="100%" height="480" loading="lazy" allow="autoplay; fullscreen; picture-in-picture; encrypted-media" allowfullscreen referrerpolicy="strict-origin-when-cross-origin" title="KDKL player"></iframe>`;
  }

  function selectExample(key, reload = true) {
    const example = examples[key];
    if (!example) return;
    selectedKey = key;

    for (const button of exampleButtons) {
      const active = button.dataset.example === key;
      button.setAttribute("aria-pressed", String(active));
      if (button.classList.contains("example-card")) button.classList.toggle("is-selected", active);
    }

    currentTitle.textContent = example.title;
    currentMeta.textContent = `${example.kind} · ${example.detail}`;
    currentId.textContent = example.id;
    playerFrame.title = example.tabTitle;
    embedCode.textContent = snippetFor(example);
    for (const code of document.querySelectorAll("[data-snippet]")) {
      code.textContent = snippetFor(examples[code.dataset.snippet]);
    }
    if (reload) playerFrame.src = example.playerPath;
  }

  function activateTab(key, updateLocation = true) {
    if (!panels[key]) return;
    for (const tab of tabs) {
      const active = tab.dataset.tab === key;
      tab.classList.toggle("is-active", active);
      if (active) tab.setAttribute("aria-current", "page");
      else tab.removeAttribute("aria-current");
    }
    for (const [name, panel] of Object.entries(panels)) panel.hidden = name !== key;
    if (key === "player" && !playerFrame.hasAttribute("src")) {
      playerFrame.src = examples[selectedKey].playerPath;
    }
    if (updateLocation) {
      const target = key === "docs" ? "/docs" : "/";
      window.history.replaceState(null, "", `${target}${key === "docs" ? "#integracao" : ""}`);
    }
  }

  async function copyText(value, button, idleLabel) {
    const originalLabel = button.textContent.trim();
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
    button.textContent = "Copiado!";
    window.setTimeout(() => {
      button.textContent = idleLabel || originalLabel;
    }, 1700);
  }

  for (const tab of tabs) {
    tab.addEventListener("click", (event) => {
      event.preventDefault();
      activateTab(tab.dataset.tab);
    });
  }

  for (const button of document.querySelectorAll("[data-open-tab]")) {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      activateTab(button.dataset.openTab);
    });
  }

  for (const button of exampleButtons) {
    button.addEventListener("click", () => selectExample(button.dataset.example));
  }

  document.getElementById("reload-player").addEventListener("click", () => {
    playerFrame.src = absoluteEmbedUrl(examples[selectedKey], true);
  });

  document.getElementById("copy-embed").addEventListener("click", (event) => {
    copyText(snippetFor(examples[selectedKey], true), event.currentTarget, "Copiar iframe");
  });

  for (const button of document.querySelectorAll("[data-copy-example]")) {
    button.addEventListener("click", () => {
      const example = examples[button.dataset.copyExample];
      if (example) copyText(snippetFor(example, true), button, "Copiar iframe");
    });
  }

  const status = document.getElementById("api-status");
  fetch("/api/v1/health", { cache: "no-store", credentials: "same-origin" })
    .then((response) => {
      if (!response.ok) throw new Error("API indisponível");
      return response.json();
    })
    .then((data) => {
      status.dataset.state = "online";
      status.querySelector(".status-label").textContent = `API online${data.version ? ` · v${data.version}` : ""}`;
    })
    .catch(() => {
      status.dataset.state = "offline";
      status.querySelector(".status-label").textContent = "API indisponível";
    });

  selectExample("stranger-things", false);
  activateTab(window.location.pathname === "/docs" || window.location.hash === "#integracao" ? "docs" : "player", false);
})();
