# Kairos Bar Browser Context — Store Listing (v0.2.0)

## Product name
Kairos Bar Browser Context

## Short description
Local browser-context awareness for Kairos Bar, with optional weather reactions.

## Full description
Kairos Bar Browser Context connects your browser to the Kairos Bar desktop companion.

It classifies the active tab locally using bundled domain lists and supported search-engine query patterns, then shares the current context with the Kairos Bar application installed on your computer. This allows Kairos to respond to supported adult-content and gambling contexts without sending your browsing URLs or search terms to a Kairos cloud service.

The extension does not read page contents, forms, passwords, or browsing history.

Optional Kai Weather Reactions can use your approximate location to retrieve current weather from Open-Meteo. Weather reactions are off by default and require both enabling the feature and granting browser location permission. You can disable the feature or revoke location access at any time.

**Requires the Kairos Bar desktop application and its native messaging host for desktop integration.** Without that local companion, browser context cannot be delivered to Kairos Bar.

## Category
Productivity

## Single purpose statement
Provide local active-tab context to the Kairos Bar desktop application so it can react to supported browsing contexts.

## Permission justifications
- tabs: read the active tab URL for local hostname and supported search-query classification.
- nativeMessaging: send the classification result to the Kairos Bar desktop application installed locally.
- alarms: refresh the active-tab context periodically.
- storage: save the optional weather settings, user-authorized rounded coordinates, and weather cache.
- <all_urls>: detect active-tab URL changes on any website so supported hostnames and search engines can be classified locally. No page content is read.
- https://api.open-meteo.com/*: fetch current weather only after the optional feature is enabled and location access is authorized.

## Remote code
No remotely hosted code is executed. Open-Meteo is used only as a data API for optional weather information.

## Data handling summary
- Website hostnames and active-tab metadata: processed locally and sent only to the locally installed Kairos Bar native host.
- Full URLs and search terms: not sent to Kairos Bar servers.
- Page contents, forms, passwords, browsing history: not collected.
- Approximate location: optional; rounded and stored locally, then sent to Open-Meteo only when weather reactions are enabled and authorized.
- Analytics, advertising, sale of data: none.

## Support URL
https://github.com/telicavelino/Kairos-Bar/issues

## Privacy policy URL
https://github.com/telicavelino/Kairos-Bar/blob/main/BROWSER_EXTENSION_PRIVACY.md

## Assets still required for final store submission
- Real screenshots of the extension options and a working Kairos Bar integration.
- Store-specific promotional tile(s) for Microsoft Edge.
- Final confirmation of developer display name, contact email, support contact, and public privacy-policy URL.
