# MET Norway (api.met.no): terms we must follow

**Binding, not advisory.** MET Norway's terms of service apply to every request this project makes, and
they say: "When using AI tools for code generation it is your responsibility to ensure that the code
follows the TOS." So any code that calls api.met.no, whoever or whatever writes it, must follow every
rule below. The function that sends the request carries a docstring that points here and repeats the
rules (CLAUDE.md, "Rules that are easy to break").

- Terms: https://docs.api.met.no/doc/TermsOfService (last revision 5 November 2026). FAQ:
  https://docs.api.met.no/doc/FAQ. Product: https://api.met.no/weatherapi/locationforecast/2.0/documentation.
- The operator read and accepted the terms on 2026-12-27 (ADR 0004). There is no button: a human in
  authority accepting them, then using the service, is the acceptance.
- Read again on 2026-12-27. **Re-read the terms when this file is more than 6 months old, or whenever
  the API answers 403 or 429**, and update this file.

## Rules

### Identification
1. Every request sends `User-Agent: golden_blue/<version> <contact>`. The contact comes from
   `GOLDEN_BLUE_MET_NORWAY_CONTACT` in `.env`. It must be a non-personal email, a website with a technical
   contact, or a public GitHub repository with issues.
2. If the contact is empty, **the source stays off**. Never send a generic, fake, random or
   browser-imitating User-Agent: that is abuse and leads to a permanent ban.

### Traffic
3. Stay far below 20 requests a second in total. Anything above that needs a special agreement.
4. Never send a HEAD followed by a GET.
5. Don't send requests in bursts at fixed times. Spread them out with a random offset, so the traffic
   stays flat.

### Caching
6. Cache every response, with its `Expires` and `Last-Modified` headers (RFC 1123 dates).
7. **Never repeat a request before its `Expires` time.**
8. On top of that, never repeat an identical request more often than **every 30 minutes in the Nordic
   region, or every 3 hours anywhere else**.
9. Repeat requests send `If-Modified-Since` set to the stored `Last-Modified`, exactly, never a time in
   the future. On `304 Not Modified`, keep the stored data.

### Request format
10. **Truncate** latitude and longitude to at most 4 decimals. Don't round. Five or more decimals can be
    answered with 403.
11. Send `altitude` as the ground height, in whole metres.
12. HTTPS only. Follow redirects, and accept gzip (`Accept-Encoding: gzip, deflate`). Use GET only.

### Responses
13. `200`: parse and cache. `304`: keep the cache.
14. `203`: the product is deprecated and will usually be shut down within about a month. Log a WARNING
    every time.
15. `429`: we are being throttled. **Stop calling MET Norway at once**, log an ERROR, and back off for at
    least an hour before trying again.
16. `403`: we are blocked. Stop calling MET Norway, log an ERROR, check the User-Agent and coordinate
    precision, and don't retry automatically. A human has to look.
17. There is no service guarantee. A failure is a normal source failure (spec §1.4).

### Licence and credit
18. The data is CC BY 4.0. Alert emails credit MET Norway, link the licence, and say that the alert is a
    derived product mixing several sources, not MET Norway's responsibility.
19. Never use "Yr" in the project's name or branding, and never suggest that MET Norway endorses it.

### Privacy
20. Requests go from this machine only. A future app must send them through a backend, not from users'
    devices, both because the terms ask for it and because MET Norway would otherwise log each user's IP
    address and location.

### Also
21. Don't send MET Norway AI-generated emails asking them to explain their terms.
