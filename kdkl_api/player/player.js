(() => {
  "use strict";

  const config = window.KDKL_PLAYER || {};
  const video = document.getElementById("video");
  const loading = document.getElementById("loading");
  const loadingTitle = document.getElementById("loading-title");
  const loadingMessage = document.getElementById("loading-message");
  const errorLayer = document.getElementById("error");
  const errorTitle = document.getElementById("error-title");
  const errorMessage = document.getElementById("error-message");
  const serverPanel = document.getElementById("server-panel");
  const serverList = document.getElementById("server-list");
  const mediaTitle = document.getElementById("media-title");
  const mediaKind = document.getElementById("media-kind");
  const mediaSubtitle = document.getElementById("media-subtitle");
  const mediaMeta = document.getElementById("media-meta");
  const serverCount = document.getElementById("server-count");
  const retryButton = document.getElementById("retry");

  let currentHls = null;
  let currentStream = null;
  let playbackData = null;

  function framed() {
    try {
      return window.self !== window.top;
    } catch (_error) {
      return true;
    }
  }

  function setLoading(title, message) {
    loadingTitle.textContent = title;
    loadingMessage.textContent = message;
    loading.hidden = false;
    errorLayer.hidden = true;
  }

  function setError(title, message) {
    loading.hidden = true;
    errorTitle.textContent = title;
    errorMessage.textContent = message;
    errorLayer.hidden = false;
  }

  function apiUrl(resource) {
    const params = new URLSearchParams();
    params.set("type", config.type || "movie");
    if (config.season !== null && config.season !== undefined) {
      params.set("season", String(config.season));
    }
    if (config.episode !== null && config.episode !== undefined) {
      params.set("episode", String(config.episode));
    }
    return `/api/v1/${resource}/${encodeURIComponent(config.identifier)}?${params.toString()}`;
  }

  async function fetchJson(url, options) {
    const response = await fetch(url, { cache: "no-store", credentials: "same-origin", ...options });
    let data = {};
    try {
      data = await response.json();
    } catch (_error) {
      data = {};
    }
    if (!response.ok) {
      const message = data && (data.message || data.mensagem);
      throw new Error(message || `O serviço respondeu HTTP ${response.status}.`);
    }
    return data;
  }

  function renderMetadata(metadata, playback) {
    const title = metadata && metadata.title || playback && playback.title || "Conteúdo";
    mediaTitle.textContent = title;
    document.title = `${title} · KDKL Player`;
    const kind = (metadata && metadata.type || config.type || "movie").toLowerCase();
    const isTv = kind === "tv";
    mediaKind.textContent = isTv ? "SÉRIE · REPRODUÇÃO SEGURA" : "FILME · REPRODUÇÃO SEGURA";

    const tags = [];
    const year = metadata && metadata.year;
    if (year) tags.push(String(year));
    const season = playback && playback.season !== null && playback.season !== undefined
      ? playback.season : config.season;
    const episode = playback && playback.episode !== null && playback.episode !== undefined
      ? playback.episode : config.episode;
    if (isTv && season !== null && season !== undefined) {
      tags.push(`T${String(season).padStart(2, "0")}`);
    }
    if (isTv && episode !== null && episode !== undefined) {
      tags.push(`E${String(episode).padStart(2, "0")}`);
    }
    mediaSubtitle.textContent = tags.length
      ? tags.join(" · ")
      : "A conexão do player usa uma sessão temporária e limitada ao conteúdo.";

    if (metadata && metadata.poster) video.poster = metadata.poster;
    if (tags.length) {
      mediaMeta.replaceChildren();
      for (const tag of tags) {
        const pill = document.createElement("span");
        pill.className = "meta-pill";
        pill.textContent = tag;
        mediaMeta.appendChild(pill);
      }
      mediaMeta.hidden = false;
    } else {
      mediaMeta.hidden = true;
    }
  }

  function subtitleTracks(stream) {
    for (const track of Array.from(video.querySelectorAll("track"))) track.remove();
    for (const subtitle of stream.subtitles || []) {
      const url = String(subtitle.url || "");
      const format = String(subtitle.format || url.split("?")[0].split(".").pop() || "").toLowerCase();
      if (!url || format !== "vtt") continue;
      const track = document.createElement("track");
      track.kind = "subtitles";
      track.src = url;
      track.label = subtitle.label || "Legenda";
      track.srclang = subtitle.language || "pt";
      track.default = false;
      video.appendChild(track);
    }
  }

  function destroyHls() {
    if (currentHls) {
      try { currentHls.destroy(); } catch (_error) { /* no-op */ }
      currentHls = null;
    }
  }

  function playStream(stream) {
    currentStream = stream;
    errorLayer.hidden = true;
    loading.hidden = false;
    loadingTitle.textContent = `Conectando a ${stream.label || "um servidor"}`;
    loadingMessage.textContent = stream.quality ? `Qualidade ${stream.quality}p` : "Aguarde enquanto a fonte inicia…";
    destroyHls();
    video.pause();
    video.removeAttribute("src");
    video.load();
    subtitleTracks(stream);

    const mediaType = String(stream.media_type || "").toLowerCase();
    const isHls = mediaType === "hls" || /\.m3u8(?:$|[?#])/i.test(stream.url || "");
    if (mediaType === "dash" || /\.mpd(?:$|[?#])/i.test(stream.url || "")) {
      setError("Formato ainda não suportado", "Esta fonte usa DASH. Escolha outro servidor ou tente em um navegador compatível.");
      return;
    }

    if (isHls && window.Hls && window.Hls.isSupported()) {
      currentHls = new window.Hls({ enableWorker: true, lowLatencyMode: false });
      currentHls.attachMedia(video);
      currentHls.on(window.Hls.Events.MEDIA_ATTACHED, () => {
        if (!currentHls) return;
        currentHls.loadSource(stream.url);
      });
      currentHls.on(window.Hls.Events.ERROR, (_event, data) => {
        if (data && data.fatal) {
          setError("A fonte não respondeu", "A transmissão pode ter expirado. Escolha outro servidor ou tente novamente.");
        }
      });
    } else if (!isHls || video.canPlayType("application/vnd.apple.mpegurl")) {
      video.src = stream.url;
      video.load();
    } else {
      setError("HLS não suportado", "Este navegador não consegue reproduzir HLS. Tente outro servidor ou outro navegador.");
      return;
    }

    const onReady = () => {
      loading.hidden = true;
      video.removeEventListener("loadedmetadata", onReady);
    };
    video.addEventListener("loadedmetadata", onReady);
    video.play().catch(() => {
      // A reprodução automática pode ser bloqueada pelo navegador; os controles seguem disponíveis.
      loading.hidden = true;
    });
  }

  function renderServers(streams, recommended) {
    serverList.replaceChildren();
    const safeStreams = Array.isArray(streams) ? streams.filter(item => item && item.url) : [];
    serverPanel.hidden = safeStreams.length === 0;
    serverCount.textContent = safeStreams.length === 1 ? "1 fonte" : `${safeStreams.length} fontes`;

    safeStreams.forEach((stream, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "server-button";
      button.setAttribute("role", "listitem");
      const isRecommended = stream.id === recommended || (!recommended && index === 0);
      button.setAttribute("aria-pressed", "false");

      const name = document.createElement("span");
      name.className = "server-name";
      const title = document.createElement("span");
      title.textContent = stream.label || `Servidor ${index + 1}`;
      name.appendChild(title);
      const detail = document.createElement("span");
      detail.className = "server-detail";
      const parts = [];
      if (stream.audio) parts.push(stream.audio);
      if (stream.media_type) parts.push(String(stream.media_type).toUpperCase());
      detail.textContent = parts.join(" · ") || "Fonte de vídeo";
      name.appendChild(detail);
      button.appendChild(name);

      const quality = document.createElement("span");
      quality.className = "server-quality";
      quality.textContent = stream.quality ? `${stream.quality}P` : "AUTO";
      button.appendChild(quality);

      button.addEventListener("click", () => {
        for (const sibling of serverList.querySelectorAll(".server-button")) {
          sibling.setAttribute("aria-pressed", "false");
        }
        button.setAttribute("aria-pressed", "true");
        playStream(stream);
      });
      serverList.appendChild(button);
      if (isRecommended && !currentStream) {
        button.setAttribute("aria-pressed", "true");
        currentStream = stream;
      }
    });

    if (currentStream) playStream(currentStream);
    else if (safeStreams.length) playStream(safeStreams[0]);
  }

  async function loadPlayer() {
    if (!framed()) {
      setError("Iframe obrigatório", "Este player só funciona incorporado em um iframe do KDKL.");
      return;
    }
    if (!config.identifier || !config.token) {
      setError("Sessão inválida", "Gere um novo código de incorporação pela API pública.");
      return;
    }

    setLoading("Preparando o player", "Consultando as fontes disponíveis…");
    try {
      const metadataUrl = apiUrl("content");
      const playbackUrl = apiUrl("playback");
      const [metadataResult, playbackResult] = await Promise.allSettled([
        fetchJson(metadataUrl),
        fetchJson(playbackUrl, { headers: { "X-KDKL-Embed-Token": config.token } }),
      ]);
      const metadata = metadataResult.status === "fulfilled" ? metadataResult.value : null;
      if (metadataResult.status === "rejected" && !metadata) {
        // O cadastro pode não ter metadados disponíveis; a reprodução ainda pode funcionar.
      }
      if (playbackResult.status !== "fulfilled") throw playbackResult.reason;
      playbackData = playbackResult.value;
      renderMetadata(metadata, playbackData);
      renderServers(playbackData.streams || [], playbackData.recommended);
      if (!playbackData.streams || playbackData.streams.length === 0) {
        setError("Nenhuma fonte disponível", "Tente novamente mais tarde ou confira se o título está disponível.");
      }
    } catch (error) {
      setError("Não foi possível carregar o vídeo", error && error.message || "Tente novamente em instantes.");
    }
  }

  retryButton.addEventListener("click", () => {
    currentStream = null;
    playbackData = null;
    serverPanel.hidden = true;
    loadPlayer();
  });

  loadPlayer();
})();
