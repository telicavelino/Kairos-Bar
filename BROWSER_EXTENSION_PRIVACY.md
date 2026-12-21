# Kairos Bar Browser Context — Privacy Policy

**Effective date: 21 December 2026**

Kairos Bar Browser Context is a companion extension for the Kairos Bar desktop application. Its purpose is to classify the active browser tab locally and communicate its current context to the Kairos Bar application installed on the same device.

## Local browsing-context processing

When the active tab changes or finishes loading, the extension reads that tab's URL through the browser tabs API. It checks the hostname against bundled adult-content and gambling domain lists. For supported search engines, it also checks selected search-query parameters against bundled Portuguese and English keyword patterns. These checks run locally in the browser.

The extension does not read page text, page contents, form entries, passwords, or browsing history. It does not send full URLs or search terms to Kairos Bar servers. Kairos Bar does not operate a cloud service for this feature.

If the Kairos Bar native messaging host is installed, the extension sends a message to that locally installed application containing the current classification state: category, hostname, confidence, timestamp, tab and window identifiers, and, for high-confidence matches, window positioning information. This communication uses the browser's native messaging mechanism on the same device; it is not sent to a Kairos Bar server. The desktop application uses this context to react to the active tab and may request closure of a tab or window that the extension has verified as a high-confidence match. The extension only honors a close request for a matching tab or window identifier that it recently recorded itself.

## Optional weather reactions

Weather reactions are optional and disabled by default. To use them, the user must enable the feature and separately authorize location access through the browser's geolocation prompt.

When enabled and authorized, the extension obtains approximate coordinates from the browser's geolocation API, rounds latitude and longitude to two decimal places, and stores them in the browser's local extension storage. It sends those coordinates to the Open-Meteo API to retrieve current weather conditions. Open-Meteo receives the coordinates and ordinary network request metadata, such as the request IP address. The extension caches the response locally for up to 30 minutes and sends only a weather category and timestamp to the local Kairos Bar native messaging host.

Weather reactions can be disabled and location authorization revoked at any time from the extension options page. Revoking authorization removes the stored coordinates and weather cache from extension storage.

Open-Meteo terms and privacy information: https://open-meteo.com/en/terms

## Storage and retention

The extension stores weather preferences, user-authorized rounded coordinates, and a short-lived weather cache in the browser's local extension storage. It does not maintain a browsing-history database. It processes the current active tab as browser events occur and communicates current state to the local native host.

Kairos Bar may store the current context it receives locally according to the desktop application's own behavior and settings. The extension does not upload this context to a Kairos Bar-operated server.

## Permissions

- **tabs:** read the active tab URL so the extension can classify its hostname and supported search query locally.
- **nativeMessaging:** communicate with the Kairos Bar desktop application through the native messaging host installed on the same device.
- **alarms:** refresh the current active-tab state periodically while the browser is running.
- **storage:** store optional weather preferences, user-authorized rounded coordinates, and the weather cache locally.
- **broad website access:** observe active-tab URL changes across websites so the extension can classify supported domains and search queries. The extension does not inspect page contents.
- **Open-Meteo host access:** retrieve current weather only when the optional weather feature is enabled and location is authorized.

The extension does not execute remotely hosted code, sell data, display advertising, or use analytics or tracking services.

## Third-party services

The optional weather feature uses Open-Meteo. It is not required for the core browsing-context classification feature. Review Open-Meteo's terms and privacy information before enabling weather reactions.

## Contact and support

For questions, bug reports, or privacy requests, use the Kairos Bar public issue tracker:
https://github.com/telicavelino/Kairos-Bar/issues

## Changes to this policy

This policy may be updated when the extension's behavior changes. The effective date above will be updated when a material change is made.
