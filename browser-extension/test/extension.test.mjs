import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

function createApiStub() {
  const state = {
    connectCalls: 0,
    portMessages: [],
    removedTabs: [],
    removedWindows: [],
    portMessageHandler: null,
    disconnectHandler: null,
    lastErrorReads: 0,
  };
  const noop = () => {};
  const makeEvent = (capture) => ({
    addListener: (listener) => {
      if (capture) capture(listener);
    },
  });
  const api = {
    storage: {
      local: {
        get: async () => ({}),
        set: async () => {},
        remove: async () => {},
      },
    },
    tabs: {
      // Keep the startup currentTab() call pending; tests invoke sendState explicitly.
      query: () => new Promise(() => {}),
      get: async () => null,
      remove: (id) => {
        state.removedTabs.push(id);
        return Promise.resolve();
      },
      onActivated: makeEvent(),
      onUpdated: makeEvent(),
    },
    windows: {
      WINDOW_ID_NONE: -1,
      get: async () => null,
      remove: (id) => {
        state.removedWindows.push(id);
        return Promise.resolve();
      },
      getLastFocused: async () => null,
      onFocusChanged: makeEvent(),
    },
    runtime: {
      get lastError() {
        state.lastErrorReads += 1;
        return undefined;
      },
      connectNative: () => {
        state.connectCalls += 1;
        return {
          onDisconnect: makeEvent((listener) => { state.disconnectHandler = listener; }),
          onMessage: makeEvent((listener) => { state.portMessageHandler = listener; }),
          postMessage: (message) => state.portMessages.push(message),
        };
      },
      sendMessage: async () => undefined,
      onMessage: makeEvent(),
      onInstalled: makeEvent(),
      onStartup: makeEvent(),
    },
    alarms: {
      create: noop,
      onAlarm: makeEvent(),
    },
  };
  return { api, state };
}

function loadBackgroundFunctions(bgPath = './background.js', options = {}) {
  const code = fs.readFileSync(bgPath, 'utf8');
  const clock = options.clock ?? { now: Date.now() };
  class FakeDate extends Date {
    static now() {
      return clock.now;
    }
  }
  const { api, state } = createApiStub();
  const wrapped = `
    (function() {
      ${code}
      return {
        classify,
        mapWeatherCondition,
        matchesHost,
        GAMBLING_HOSTS,
        ADULT_HOSTS,
        SEARCH_ENGINES,
        sendState,
        ensurePort,
        getBackoffDelay,
        safeBrowsingTargets,
      };
    })()
  `;
  const sandbox = {
    URL,
    URLSearchParams,
    Set,
    Map,
    Number,
    String,
    Array,
    Object,
    Date: FakeDate,
    Math,
    RegExp,
    Error,
    TypeError,
    fetch: async () => ({ ok: false }),
    console,
  };
  sandbox.globalThis = { browser: api, chrome: api };
  const functions = vm.runInNewContext(wrapped, sandbox, { filename: bgPath });
  return { ...functions, state, clock, api };
}

test('characterization: matchesHost enforces dot boundary', () => {
  const { matchesHost, GAMBLING_HOSTS, ADULT_HOSTS } = loadBackgroundFunctions('./background.js');
  const g1 = ['evil', 'bet365.com'].join('');
  const g2 = ['my', 'elephantbet.com'].join('');
  const a1 = ['not', 'pornhub.com'].join('');
  const gSub = ['sub', 'bet365.com'].join('.');
  const aSub = ['sub', 'pornhub.com'].join('.');

  assert.equal(matchesHost(g1, GAMBLING_HOSTS), false);
  assert.equal(matchesHost(g2, GAMBLING_HOSTS), false);
  assert.equal(matchesHost(a1, ADULT_HOSTS), false);
  assert.equal(matchesHost(gSub, GAMBLING_HOSTS), true);
  assert.equal(matchesHost(aSub, ADULT_HOSTS), true);
});

test('characterization: classify current behavior and edge cases', () => {
  const { classify } = loadBackgroundFunctions('./background.js');
  const ebHost = ['www', 'elephantbet', 'co', 'ao'].join('.');
  const phSub = ['sub', 'pornhub', 'com'].join('.');
  const aoSearch = ['google', 'co', 'ao'].join('.');

  const actualEb = classify(`https://${ebHost}/sports`);
  assert.equal(actualEb.category, 'gambling');
  assert.equal(actualEb.host, ['elephantbet', 'co', 'ao'].join('.'));
  assert.equal(actualEb.confidence, 'none');
  const actualPh = classify(`https://${phSub}/video`);
  assert.equal(actualPh.category, 'adult');
  assert.equal(actualPh.host, phSub);
  assert.equal(actualPh.confidence, 'high');
  const actualGSearch = classify('https://www.google.com/search?q=casas+de+apostas');
  assert.equal(actualGSearch.category, 'gambling_search');
  assert.equal(actualGSearch.host, 'google.com');
  assert.equal(actualGSearch.confidence, 'none');
  const actualASearch = classify('https://www.google.com/search?q=porn+blocker');
  assert.equal(actualASearch.category, 'adult_search');
  assert.equal(actualASearch.host, 'google.com');
  assert.equal(actualASearch.confidence, 'none');
  const actualAoSearch = classify(`https://${aoSearch}/search?q=porn`);
  assert.equal(actualAoSearch.category, 'adult_search');
  assert.equal(actualAoSearch.host, aoSearch);
  assert.equal(actualAoSearch.confidence, 'none');
  const actualAoGamblingSearch = classify(`https://${aoSearch}/search?q=casas+de+apostas`);
  assert.equal(actualAoGamblingSearch.category, 'gambling_search');
  assert.equal(actualAoGamblingSearch.confidence, 'none');
  assert.equal(classify(`https://${aoSearch}.evil.org/search?q=porn`).category, 'none');
  assert.equal(classify(`https://not${aoSearch}/search?q=porn`).category, 'none');
  const actualOddsSearch = classify('https://www.google.com/search?q=log+odds+ratio');
  assert.equal(actualOddsSearch.category, 'none');
  assert.equal(actualOddsSearch.host, 'google.com');
  assert.equal(actualOddsSearch.confidence, 'none');
  const actualExample = classify('https://example.com/page');
  assert.equal(actualExample.category, 'none');
  assert.equal(actualExample.host, 'example.com');
  assert.equal(actualExample.confidence, 'none');
  const actualInvalid = classify('not-a-valid-url');
  assert.equal(actualInvalid.category, 'none');
  assert.equal(actualInvalid.host, '');
  assert.equal(actualInvalid.confidence, 'none');
});

test('expanded adult sites: major video, creator, webcam and community domains are recognized', () => {
  const { classify } = loadBackgroundFunctions('./background.js');
  const domains = [
    'tube8.com', 'eporner.com', 'beeg.com', 'fansly.com', 'manyvids.com',
    'chaturbate.com', 'stripchat.com', 'livejasmin.com', 'cam4.com',
    'redgifs.com', 'rule34.xxx', 'e621.net', 'literotica.com', 'nhentai.net'
  ];
  for (const domain of domains) {
    const result = classify(`https://www.${domain}/`);
    assert.equal(result.category, 'adult', domain);
    assert.equal(result.confidence, 'high', domain);
  }
});

test('expanded gambling sites: international operators and casino platforms are recognized', () => {
  const { classify } = loadBackgroundFunctions('./background.js');
  const domains = [
    'betfair.com', 'pinnacle.com', 'unibet.com', 'bwin.com', 'williamhill.com',
    'betsson.com', 'melbet.com', 'betwinner.com', 'stake.com', 'pokerstars.com',
    'ggpoker.com', 'draftkings.com', 'fanduel.com', 'betmgm.com', 'roobet.com', 'bc.game'
  ];
  for (const domain of domains) {
    assert.equal(classify(`https://${domain}/`).category, 'gambling', domain);
  }
});

test('expanded search engines: Brave, Ecosia, Startpage, Qwant and regional engines are checked', () => {
  const { classify } = loadBackgroundFunctions('./background.js');
  const urls = [
    'https://search.brave.com/search?q=porn',
    'https://www.ecosia.org/search?q=porn',
    'https://www.startpage.com/sp/search?query=porn',
    'https://www.qwant.com/?q=porn',
    'https://www.baidu.com/s?wd=porn',
    'https://search.naver.com/search.naver?query=porn',
    'https://search.seznam.cz/?q=porn',
    'https://swisscows.com/en/web?query=porn'
  ];
  for (const url of urls) assert.equal(classify(url).category, 'adult_search', url);
});

test('gambling search: odds requires an accompanying betting term', () => {
  const { classify } = loadBackgroundFunctions('./background.js');
  const search = (q) => classify(`https://www.google.com/search?q=${encodeURIComponent(q)}`).category;

  assert.equal(search('odds ratio'), 'none');
  assert.equal(search('odds of survival'), 'none');
  assert.equal(search('probability odds'), 'none');
  assert.equal(search('log odds ratio'), 'none');
  assert.equal(search('betting odds'), 'gambling_search');
  assert.equal(search('odds apostas'), 'gambling_search');
});

test('characterization: mapWeatherCondition current behavior and gaps', () => {
  const { mapWeatherCondition } = loadBackgroundFunctions('./background.js');

  assert.equal(mapWeatherCondition(95, 22), 'storm');
  assert.equal(mapWeatherCondition(61, 18), 'rain');
  assert.equal(mapWeatherCondition(71, -1), 'snow');
  assert.equal(mapWeatherCondition(45, 7), 'cold');
  assert.equal(mapWeatherCondition(45, 31), 'hot');
  assert.equal(mapWeatherCondition(1, 20), 'pleasant');
  assert.equal(mapWeatherCondition(2, 28), 'clear');
  assert.equal(mapWeatherCondition(45, 20), 'none');
  assert.equal(mapWeatherCondition(48, 15), 'none');
  assert.equal(mapWeatherCondition(10, 11), 'none');
  assert.equal(mapWeatherCondition(10, 28), 'none');
});

test('Safe Browsing: a sent high-confidence tab can be closed once', async () => {
  const env = loadBackgroundFunctions();
  await env.sendState({ id: 41, windowId: 7, url: 'https://pornhub.com/video' });
  assert.equal(env.safeBrowsingTargets.has('tab:41'), true);

  env.state.portMessageHandler({
    type: 'kairos_safe_browsing_close',
    action: 'tab',
    tab_id: 41,
  });
  assert.deepEqual(env.state.removedTabs, [41]);
  assert.equal(env.safeBrowsingTargets.has('tab:41'), false);

  // A consumed authorization cannot be replayed.
  env.state.portMessageHandler({
    type: 'kairos_safe_browsing_close',
    action: 'tab',
    tab_id: 41,
  });
  assert.deepEqual(env.state.removedTabs, [41]);
});

test('Safe Browsing: unknown, expired and non-integer IDs are ignored', async () => {
  const env = loadBackgroundFunctions();
  await env.sendState({ id: 42, windowId: 8, url: 'https://pornhub.com/video' });

  env.state.portMessageHandler({
    type: 'kairos_safe_browsing_close',
    action: 'tab',
    tab_id: 9999,
  });
  env.state.portMessageHandler({
    type: 'kairos_safe_browsing_close',
    action: 'tab',
    tab_id: 42.5,
  });
  assert.deepEqual(env.state.removedTabs, []);

  env.clock.now += 5 * 60 * 1000;
  env.state.portMessageHandler({
    type: 'kairos_safe_browsing_close',
    action: 'tab',
    tab_id: 42,
  });
  assert.deepEqual(env.state.removedTabs, []);
  assert.equal(env.safeBrowsingTargets.has('tab:42'), false);
});

test('Safe Browsing: window targets are independently authorized', async () => {
  const env = loadBackgroundFunctions();
  await env.sendState({ id: 43, windowId: 9, url: 'https://pornhub.com/video' });

  env.state.portMessageHandler({
    type: 'kairos_safe_browsing_close',
    action: 'window',
    window_id: 9,
  });
  assert.deepEqual(env.state.removedWindows, [9]);
  assert.equal(env.safeBrowsingTargets.has('window:9'), false);
});

test('Safe Browsing: target map is capped at 50 oldest-first entries', async () => {
  const env = loadBackgroundFunctions();
  for (let i = 1; i <= 26; i += 1) {
    await env.sendState({
      id: i,
      windowId: 100 + i,
      url: 'https://pornhub.com/video',
    });
    env.clock.now += 1;
  }

  assert.equal(env.safeBrowsingTargets.size, 50);
  assert.equal(env.safeBrowsingTargets.has('tab:1'), false);
  assert.equal(env.safeBrowsingTargets.has('window:101'), false);
  assert.equal(env.safeBrowsingTargets.has('tab:26'), true);
});

test('native host backoff grows exponentially, caps at five minutes, and resets', () => {
  const env = loadBackgroundFunctions();

  assert.equal(env.getBackoffDelay(1), 1000);
  assert.equal(env.getBackoffDelay(2), 2000);
  assert.equal(env.getBackoffDelay(3), 4000);
  assert.equal(env.getBackoffDelay(4), 8000);
  assert.equal(env.getBackoffDelay(20), 5 * 60 * 1000);
  assert.equal(env.getBackoffDelay(100), 5 * 60 * 1000);

  env.ensurePort();
  env.state.disconnectHandler();
  env.clock.now += 1000;
  env.ensurePort();
  assert.equal(env.state.connectCalls, 2);

  // A message resets the failure count: the next disconnect gets a 1s, not 2s, delay.
  env.state.portMessageHandler({ type: 'ordinary-native-message' });
  env.state.disconnectHandler();
  env.clock.now += 999;
  assert.equal(env.ensurePort(), null);
  assert.equal(env.state.connectCalls, 2);
  env.clock.now += 1;
  env.ensurePort();
  assert.equal(env.state.connectCalls, 3);
});

test('native host backoff skips connectNative before the deadline and resets after a 10s connection', () => {
  const env = loadBackgroundFunctions();

  env.ensurePort();
  env.state.disconnectHandler();

  env.clock.now += 1000;
  env.ensurePort();
  assert.equal(env.state.connectCalls, 2);

  // A connection lasting 10s resets the failure count before its disconnect.
  env.clock.now += 10_000;
  env.state.disconnectHandler();
  env.clock.now += 999;
  assert.equal(env.ensurePort(), null);
  assert.equal(env.state.connectCalls, 2);
  env.clock.now += 1;
  env.ensurePort();
  assert.equal(env.state.connectCalls, 3);
  assert.ok(env.state.lastErrorReads >= 2);
});
