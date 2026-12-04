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
  let mediaErrorHandler = null;
  const failedStreamIds = new Set();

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
      const error = new Error(message || `O serviço respondeu HTTP ${response.status}.`);
      error.status = response.status;
      error.code = data && data.erro;
      error.action = data && (data.proxima_acao || data.next_step);
      throw error;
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

  function clearMediaErrorHandler() {
    if (mediaErrorHandler) {
      video.removeEventListener("error", mediaErrorHandler);
      mediaErrorHandler = null;
    }
  }

  function markSelectedServer(stream) {
    for (const button of serverList.querySelectorAll(".server-button")) {
      button.setAttribute("aria-pressed", String(button.dataset.streamId === String(stream.id)));
    }
  }

  function failoverStream(stream, reason) {
    const streamId = String(stream && stream.id || "");
    if (!stream || currentStream !== stream || failedStreamIds.has(streamId)) return;
    failedStreamIds.add(streamId);
    clearMediaErrorHandler();
    destroyHls();

    const candidates = playbackData && Array.isArray(playbackData.streams)
      ? playbackData.streams : [];
    const next = candidates.find(candidate => candidate && candidate.url
      && !failedStreamIds.has(String(candidate.id || "")));
    if (!next) {
      const detail = reason ? `${reason} ` : "";
      setError(
        "Nenhuma fonte respondeu",
        `${detail}Todas as fontes disponíveis falharam. Tente novamente mais tarde.`,
      );
      return;
    }

    markSelectedServer(next);
    setLoading("Trocando de fonte", `A fonte não respondeu. Tentando ${next.label || "outro servidor"}…`);
    playStream(next);
  }

  function playStream(stream) {
    currentStream = stream;
    errorLayer.hidden = true;
    loading.hidden = false;
    loadingTitle.textContent = `Conectando a ${stream.label || "um servidor"}`;
    loadingMessage.textContent = stream.quality ? `Qualidade ${stream.quality}p` : "Aguarde enquanto a fonte inicia…";
    clearMediaErrorHandler();
    destroyHls();
    video.pause();
    video.removeAttribute("src");
    video.load();
    subtitleTracks(stream);

    const mediaType = String(stream.media_type || "").toLowerCase();
    const isHls = mediaType === "hls" || /\.m3u8(?:$|[?#])/i.test(stream.url || "");
    if (mediaType === "dash" || /\.mpd(?:$|[?#])/i.test(stream.url || "")) {
      failoverStream(stream, "Esta fonte usa DASH, formato ainda não suportado pelo player.");
      return;
    }

    if (isHls && window.Hls && window.Hls.isSupported()) {
      const hls = new window.Hls({ enableWorker: true, lowLatencyMode: false });
      currentHls = hls;
      hls.attachMedia(video);
      hls.on(window.Hls.Events.MEDIA_ATTACHED, () => {
        if (currentHls !== hls) return;
        hls.loadSource(stream.url);
      });
      hls.on(window.Hls.Events.ERROR, (_event, data) => {
        if (currentHls === hls && data && data.fatal) {
          failoverStream(stream, "A fonte de vídeo não respondeu.");
        }
      });
    } else if (!isHls || video.canPlayType("application/vnd.apple.mpegurl")) {
      video.src = stream.url;
      video.load();
    } else {
      failoverStream(stream, "HLS não é suportado neste navegador.");
      return;
    }

    mediaErrorHandler = () => failoverStream(stream, "A fonte de vídeo falhou.");
    video.addEventListener("error", mediaErrorHandler, { once: true });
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
    currentStream = null;
    failedStreamIds.clear();
    const safeStreams = Array.isArray(streams) ? streams.filter(item => {
      if (!item || !item.url) return false;
      if (item.expires_at === null || item.expires_at === undefined || item.expires_at === "") return true;
      const expiration = Number(item.expires_at);
      return !Number.isFinite(expiration) || expiration * 1000 > Date.now() + 5000;
    }) : [];
    if (playbackData) playbackData.streams = safeStreams;
    serverPanel.hidden = safeStreams.length === 0;
    serverCount.textContent = safeStreams.length === 1 ? "1 fonte" : `${safeStreams.length} fontes`;

    safeStreams.forEach((stream, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "server-button";
      button.dataset.streamId = String(stream.id || "");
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
        failedStreamIds.delete(String(stream.id || ""));
        markSelectedServer(stream);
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
      const message = error && error.message || "Tente novamente em instantes.";
      if (error && (error.status === 502 || error.status === 503)) {
        const action = error.action ? ` ${error.action}` : "";
        setError("Fontes temporariamente indisponíveis", `${message}${action}`);
        return;
      }
      setError("Não foi possível carregar o vídeo", message);
    }
  }

  retryButton.addEventListener("click", () => {
    // Re-open the iframe endpoint so an expired playback token is renewed too.
    window.location.reload();
  });

  loadPlayer();
})();
