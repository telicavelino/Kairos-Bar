const api = globalThis.browser ?? globalThis.chrome;
const enabledBox = document.getElementById("weather-enabled");
const authBtn = document.getElementById("auth-btn");
const revokeBtn = document.getElementById("revoke-btn");
const locStatus = document.getElementById("loc-status");
const weatherStatus = document.getElementById("weather-status");

async function loadState() {
  const data = await api.storage.local.get(["weatherEnabled", "weatherAuthorized", "weatherCoords", "weatherCache"]);
  enabledBox.checked = Boolean(data.weatherEnabled);
  locStatus.textContent = data.weatherAuthorized && data.weatherCoords
    ? "Localização autorizada localmente."
    : "Sem autorização ativa.";
  if (data.weatherCache?.condition && data.weatherCache.condition !== "none") {
    weatherStatus.textContent = `Último estado: ${data.weatherCache.condition} (${data.weatherCache.tempC}°C)`;
  } else {
    weatherStatus.textContent = "";
  }
}

enabledBox.addEventListener("change", async () => {
  await api.storage.local.set({ weatherEnabled: enabledBox.checked });
  api.runtime.sendMessage({ type: "kairos-weather-refresh" }).catch(() => {});
});

authBtn.addEventListener("click", () => {
  if (!navigator.geolocation) {
    locStatus.textContent = "Geolocalização indisponível neste navegador.";
    return;
  }
  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      await api.storage.local.set({
        weatherAuthorized: true,
        weatherCoords: {
          lat: Number(pos.coords.latitude.toFixed(2)),
          lon: Number(pos.coords.longitude.toFixed(2)),
        },
      });
      await loadState();
      api.runtime.sendMessage({ type: "kairos-weather-refresh" }).catch(() => {});
    },
    () => {
      locStatus.textContent = "Permissão de localização recusada.";
    },
    { maximumAge: 600000, timeout: 8000 }
  );
});

revokeBtn.addEventListener("click", async () => {
  await api.storage.local.remove(["weatherAuthorized", "weatherCoords", "weatherCache"]);
  await loadState();
  api.runtime.sendMessage({ type: "kairos-weather-refresh" }).catch(() => {});
});

loadState();
