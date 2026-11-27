# Vendored front-end files (WP-02)

Served from `/static/vendor/`, so the pages make no request to a CDN. Downloaded on 2026-11-27 from unpkg.com and
checked byte for byte against cdn.jsdelivr.net (same SHA-256).

| File | Version | SHA-256 |
|---|---|---|
| `htmx-1.9.12.min.js` | htmx.org 1.9.12 (SRI sha384-ujb1lZYygJmzgSwoxRggbCHcjc0rB2XoQrxeTUQyRjrOnlCoYta87iKBWq3EsdM2) | `449317ade7881e949510db614991e195c3a099c4c791c24dacec55f9f4a2a452` |
| `alpine-3.14.9.min.js` | alpinejs 3.14.9 (`dist/cdn.min.js`; was the unpinned `3.x.x`) | `3ed1eed252488921df65e363d6715deb04d7f92aaedb9e52199fdf73cb1e0ad3` |
| `fonts/Geist-Variable.woff2` | geist 1.3.1 | `28258d0621216948416a859d32487ab6ad1c9effa0d08795698e70be3c917630` |
| `fonts/GeistMono-Variable.woff2` | geist 1.3.1 | `5bc6413e82be410dc057feccee55160495b999d0fe212b7b6c6499b29b8b1e4a` |

To upgrade: download the new version from both CDNs, compare the hashes, replace the file, update the name in
`templates/base.html` and this table.
