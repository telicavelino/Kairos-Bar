/* Kairos browser context + optional Kai Weather Reactions + Safe Browsing bridge.
 * URL and search text are never sent to the native host; only category + hostname,
 * optional coarse weather condition, and tab/window IDs for local Safe Browsing. */
const api = globalThis.browser ?? globalThis.chrome;
const HOST = "app.kairos.bar.browser_context";
const WEATHER_CACHE_MS = 30 * 60 * 1000;
const GAMBLING_HOSTS = [
  // Angola and regional operators.
  "elephantbet.com", "elephantbet.co.ao", "bantubet.co.ao", "premierbet.co.ao", "kwanzabet.ao", "mojabet.co.ao", "888bets.co.ao", "21bet.ao",
  // International sportsbooks and betting operators.
  "betway.com", "1xbet.com", "bet365.com", "sportingbet.com", "betano.com", "betclic.com", "betfair.com", "pinnacle.com", "unibet.com", "bwin.com", "williamhill.com", "betsson.com", "10bet.com", "parimatch.com", "melbet.com", "betwinner.com", "22bet.com", "stake.com", "dafabet.com",
  // Online casinos and poker platforms.
  "888casino.com", "casino.com", "888poker.com", "pokerstars.com", "partypoker.com", "ggpoker.com", "betmgm.com", "draftkings.com", "fanduel.com", "caesars.com", "hardrock.bet", "roobet.com", "bc.game", "gg.bet"
];
const ADULT_HOSTS = [
  // Adult video and tube platforms.
  "pornhub.com", "xvideos.com", "xnxx.com", "xhamster.com", "redtube.com", "youporn.com", "spankbang.com", "tube8.com", "tnaflix.com", "porntrex.com", "porngo.com", "beeg.com", "eporner.com", "drtuber.com", "nuvid.com", "fapello.com", "erome.com", "motherless.com", "hclips.com", "sexvid.xxx", "porn.com",
  // Adult creator, webcam and live-stream platforms.
  "onlyfans.com", "fansly.com", "manyvids.com", "justfor.fans", "chaturbate.com", "stripchat.com", "livejasmin.com", "cam4.com", "myfreecams.com", "bongacams.com", "flirt4free.com", "imlive.com", "adultfriendfinder.com", "camsoda.com", "streamate.com", "mfc.com",
  // Adult image, story and community platforms.
  "redgifs.com", "rule34.xxx", "e621.net", "literotica.com", "hentai-foundry.com", "nhentai.net", "gelbooru.com", "danbooru.donmai.us", "sankakucomplex.com"
];
const SEARCH_ENGINES = new Set([
  // Original nine hosts retained.
  "google.com", "www.google.com",
  "bing.com", "www.bing.com",
  "search.yahoo.com",
  "duckduckgo.com", "www.duckduckgo.com",
  "yandex.com", "www.yandex.com",
  // Explicit Google regional domains (no wildcard matching).
  "google.co.ao", "www.google.co.ao",
  "google.pt", "www.google.pt",
  "google.com.br", "www.google.com.br",
  "google.co.uk", "www.google.co.uk",
  "google.fr", "www.google.fr",
  "google.es", "www.google.es",
  "google.de", "www.google.de",
  "google.it", "www.google.it",
  "google.com.au", "www.google.com.au",
  "google.ca", "www.google.ca",
  "google.co.nz", "www.google.co.nz",
  "google.co.za", "www.google.co.za",
  "google.co.in", "www.google.co.in",
  "google.co.jp", "www.google.co.jp",
  "google.com.mx", "www.google.com.mx",
  "google.com.ar", "www.google.com.ar",
  "google.com.sg", "www.google.com.sg",
  "google.com.tr", "www.google.com.tr",
  "google.nl", "www.google.nl",
  "google.be", "www.google.be",
  "google.ch", "www.google.ch",
  "google.at", "www.google.at",
  "google.ie", "www.google.ie",
  "google.se", "www.google.se",
  "google.no", "www.google.no",
  "google.dk", "www.google.dk",
  "google.fi", "www.google.fi",
  "google.gr", "www.google.gr",
  "google.pl", "www.google.pl",
  "google.cz", "www.google.cz",
  "google.hu", "www.google.hu",
  "google.ro", "www.google.ro",
  "google.co.kr", "www.google.co.kr",
  "google.com.tw", "www.google.com.tw",
  "google.com.hk", "www.google.com.hk",
  "google.com.vn", "www.google.com.vn",
  "google.co.id", "www.google.co.id",
  "google.com.ph", "www.google.com.ph",
  "google.com.my", "www.google.com.my",
  "google.com.ng", "www.google.com.ng",
  "google.com.eg", "www.google.com.eg",
  // Other established regional search hosts.
  "cn.bing.com",
  "search.yahoo.co.jp",
  "html.duckduckgo.com",
  "yandex.ru", "www.yandex.ru",
  "yandex.com.tr", "www.yandex.com.tr",
  "yandex.kz", "www.yandex.kz",
  "yandex.by", "www.yandex.by",
  // Additional privacy-focused and regional search engines.
  "search.brave.com", "brave.com",
  "ecosia.org", "www.ecosia.org",
  "startpage.com", "www.startpage.com",
  "qwant.com", "www.qwant.com",
  "baidu.com", "www.baidu.com",
  "search.naver.com",
  "search.seznam.cz",
  "swisscows.com", "www.swisscows.com",
  "search.aol.com",
]);
const SEARCH_KEYS = ["q", "query", "p", "text", "wd", "keyword"];
const TERMS = [
  ["adult_search", /\b(porn|pornografia|pornographic|xxx|hentai|nudes?|naked|nudity|sexo explícito|sexualmente explícito|sexually explicit|adult content|adult videos?|prostituição|prostitutas?|escort|camgirls?|webcam sex|onlyfans leaks|conteúdo adulto|conteudo adulto|vídeos pornográficos|videos pornograficos)\b/i],
  ["gambling_search", /\b(apostas?|apostar|casas de apostas|casino|cassino|sports betting|betting sites?|sportsbook|bookmaker|roleta online|slots online|jogos de azar|poker online|bingo online)\b|(?=.*\bodds\b)(?=.*\b(betting|apostas?|bet|casino|cassino)\b)/i]
];
function matchesHost(host, domains) {
  return domains.some(domain => host === domain || host.endsWith("." + domain));
}
function classify(rawUrl) {
  let url;
  try { url = new URL(rawUrl); } catch { return {category: "none", host: "", confidence: "none"}; }
  const host = url.hostname.toLowerCase().replace(/^www\./, "");
  if (matchesHost(host, GAMBLING_HOSTS)) return {category: "gambling", host, confidence: "none"};
  if (matchesHost(host, ADULT_HOSTS)) return {category: "adult", host, confidence: "high"};
  if (SEARCH_ENGINES.has(url.hostname.toLowerCase())) {
    const query = SEARCH_KEYS.map(key => url.searchParams.get(key) || "").join(" ").slice(0, 1200);
    for (const [category, pattern] of TERMS) if (pattern.test(query)) return {category, host, confidence: "none"};
  }
  return {category: "none", host, confidence: "none"};
}
function mapWeatherCondition(code, tempC) {
  if ([95, 96, 99].includes(code)) return "storm";
  if ((code >= 51 && code <= 67) || (code >= 80 && code <= 82)) return "rain";
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return "snow";
  if (typeof tempC === "number" && tempC <= 8) return "cold";
  if (typeof tempC === "number" && tempC >= 30) return "hot";
  if (code <= 3 && typeof tempC === "number" && tempC >= 14 && tempC <= 26) return "pleasant";
  return code <= 3 ? "clear" : "none";
}
async function getWeatherPayload() {
  try {
    if (!api.storage?.local) return { weather_condition: "none", weather_timestamp: 0 };
    const data = await api.storage.local.get(["weatherEnabled", "weatherAuthorized", "weatherCoords", "weatherCache"]);
    if (!data.weatherEnabled || !data.weatherAuthorized || !data.weatherCoords) {
      return { weather_condition: "none", weather_timestamp: 0 };
    }
    const now = Date.now();
    if (data.weatherCache && (now - data.weatherCache.fetchedAt) < WEATHER_CACHE_MS) {
      return { weather_condition: data.weatherCache.condition || "none", weather_timestamp: data.weatherCache.fetchedAt / 1000 };
    }
    const { lat, lon } = data.weatherCoords;
    const url = `https://api.open-meteo.com/v1/forecast?latitude=${encodeURIComponent(lat)}&longitude=${encodeURIComponent(lon)}&current=temperature_2m,weather_code&timezone=auto`;
    const resp = await fetch(url);
    if (!resp.ok) return { weather_condition: "none", weather_timestamp: 0 };
    const json = await resp.json();
    const tempC = json?.current?.temperature_2m;
    const code = Number(json?.current?.weather_code ?? 0);
    const condition = mapWeatherCondition(code, tempC);
    await api.storage.local.set({ weatherCache: { condition, tempC, fetchedAt: now } });
    return { weather_condition: condition, weather_timestamp: now / 1000 };
  } catch (_) {
    return { weather_condition: "none", weather_timestamp: 0 };
  }
}
let port;
let connectedAt = 0;
let consecutiveFailures = 0;
let nextConnectAt = 0;
const SAFE_BROWSING_TTL_MS = 5 * 60 * 1000;
const SAFE_BROWSING_MAX_TARGETS = 50;
const safeBrowsingTargets = new Map();

function getBackoffDelay(failureCount) {
  const exponent = Math.max(0, Math.min(30, failureCount - 1));
  return Math.min(1000 * (2 ** exponent), 5 * 60 * 1000);
}

function resetConnectionFailures() {
  consecutiveFailures = 0;
  nextConnectAt = 0;
}

function pruneSafeBrowsingTargets(now = Date.now()) {
  for (const [key, timestamp] of safeBrowsingTargets) {
    const age = now - timestamp;
    if (age < 0 || age >= SAFE_BROWSING_TTL_MS) safeBrowsingTargets.delete(key);
  }
}

function rememberSafeBrowsingTarget(kind, id, now = Date.now()) {
  if (!Number.isInteger(id)) return;
  const key = kind + ":" + id;
  safeBrowsingTargets.delete(key);
  safeBrowsingTargets.set(key, now);
  pruneSafeBrowsingTargets(now);
  while (safeBrowsingTargets.size > SAFE_BROWSING_MAX_TARGETS) {
    const oldestKey = safeBrowsingTargets.keys().next().value;
    safeBrowsingTargets.delete(oldestKey);
  }
}

function handleSafeBrowsingClose(msg) {
  if (!msg || msg.type !== "kairos_safe_browsing_close") return;
  const isWindow = msg.action === "window";
  const kind = isWindow ? "window" : "tab";
  const id = isWindow ? msg.window_id : msg.tab_id;
  if (!Number.isInteger(id)) {
    console.warn("Kairos ignored an invalid Safe Browsing close request.");
    return;
  }

  const key = kind + ":" + id;
  pruneSafeBrowsingTargets();
  if (!safeBrowsingTargets.has(key)) {
    console.warn("Kairos ignored an unverified or expired Safe Browsing close request.");
    return;
  }

  safeBrowsingTargets.delete(key);
  try {
    const closing = isWindow ? api.windows.remove(id) : api.tabs.remove(id);
    closing?.catch?.(() => {});
  } catch (_) {
    // The target is consumed even if the browser refuses the close operation.
  }
}

function ensurePort() {
  if (port) {
    if (Date.now() - connectedAt >= 10_000) resetConnectionFailures();
    return port;
  }
  if (Date.now() < nextConnectAt) return null;

  try {
    port = api.runtime.connectNative(HOST);
  } catch (_) {
    consecutiveFailures += 1;
    nextConnectAt = Date.now() + getBackoffDelay(consecutiveFailures);
    return null;
  }

  connectedAt = Date.now();
  const activePort = port;
  activePort.onDisconnect.addListener(() => {
    // Reading lastError inside the event callback prevents an unchecked runtime.lastError.
    const lastError = api.runtime.lastError;
    void lastError;
    if (Date.now() - connectedAt >= 10_000) resetConnectionFailures();
    if (port === activePort) port = null;
    connectedAt = 0;
    consecutiveFailures += 1;
    nextConnectAt = Date.now() + getBackoffDelay(consecutiveFailures);
  });
  activePort.onMessage?.addListener((msg) => {
    resetConnectionFailures();
    handleSafeBrowsingClose(msg);
  });
  return activePort;
}
async function getWindowBounds(windowId) {
  try {
    if (typeof windowId !== "number" || !api.windows?.get) return null;
    const win = await api.windows.get(windowId);
    if (win && typeof win.left === "number" && typeof win.width === "number") {
      return { left: Math.round(win.left), width: Math.round(win.width) };
    }
  } catch (_) {}
  return null;
}
async function sendState(tab) {
  const weather = await getWeatherPayload();
  if (!tab || !tab.url) {
    try {
      ensurePort().postMessage({active:false, category:"none", host:"", confidence:"none", timestamp:Date.now()/1000, ...weather});
    } catch (_) { port = null; }
    return;
  }
  const result = classify(tab.url);
  const windowBounds = result.confidence === "high" ? await getWindowBounds(tab.windowId) : null;
  const eventId = result.confidence === "high" ? `${tab.id ?? 0}:${tab.windowId ?? 0}:${result.host}` : "";
  try {
    const activePort = ensurePort();
    if (!activePort) return;
    activePort.postMessage({
      active: result.category !== "none",
      category: result.category,
      host: result.host,
      confidence: result.confidence,
      event_id: eventId,
      tab_id: typeof tab.id === "number" ? tab.id : null,
      window_id: typeof tab.windowId === "number" ? tab.windowId : null,
      window_bounds: windowBounds,
      timestamp: Date.now() / 1000,
      ...weather,
    });
    if (result.confidence === "high") {
      const sentAt = Date.now();
      rememberSafeBrowsingTarget("tab", tab.id, sentAt);
      rememberSafeBrowsingTarget("window", tab.windowId, sentAt);
    }
  } catch (_) { port = null; }
}
function currentTab() {
  const result = api.tabs.query({active: true, lastFocusedWindow: true});
  if (result && typeof result.then === "function") result.then(tabs => sendState(tabs && tabs[0]));
  else api.tabs.query({active: true, lastFocusedWindow: true}, tabs => sendState(tabs && tabs[0]));
}
api.tabs.onActivated.addListener(currentTab);
api.tabs.onUpdated.addListener((id, change, tab) => { if (change.status === "complete" || change.url) { const result = api.tabs.query({active: true, lastFocusedWindow: true}); const done = tabs => { if (tabs?.[0]?.id === id) sendState(tab); }; if (result && typeof result.then === "function") result.then(done); else api.tabs.query({active: true, lastFocusedWindow: true}, done); } });
api.windows.onFocusChanged.addListener(windowId => { if (windowId === api.windows.WINDOW_ID_NONE) { getWeatherPayload().then(weather => { try { ensurePort().postMessage({active:false, category:"none", host:"", confidence:"none", timestamp:Date.now()/1000, ...weather}); } catch (_) { port = null; } }); } else currentTab(); });
api.runtime.onMessage?.addListener((msg) => { if (msg?.type === "kairos-weather-refresh") currentTab(); });
api.runtime.onInstalled.addListener(() => api.alarms.create("kairos-heartbeat", {periodInMinutes: 0.5}));
api.runtime.onStartup.addListener(() => { api.alarms.create("kairos-heartbeat", {periodInMinutes: 0.5}); currentTab(); });
api.alarms.onAlarm.addListener(alarm => { if (alarm.name === "kairos-heartbeat") currentTab(); });

currentTab();
