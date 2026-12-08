# Preparing an authenticated Azure demo

Optivaryn has been verified on local Linux. This configuration targets Linux App Service with a single Python 3.12 worker. Azure startup, access control, filesystem semantics, playback and performance remain to be verified on an approved instance.

## Capacity and storage

The largest local test used approximately 866 MB peak resident memory with a 6000 × 6000 image. Basic B1 (1.75 GB) is a candidate for a disposable demo, subject to a load check under App Service and current regional pricing. B2 (3.5 GB) provides more memory if the measured headroom is insufficient. Obtain a quote for one instance in the actual deployment region and billing currency, including any logging or transfer costs, before selecting a plan. [Linux App Service pricing](https://azure.microsoft.com/en-us/pricing/details/app-service/linux/)

SQLite uses WAL and needs reliable local locking and shared memory. App Service's persistent content share must be kept outside the SQLite data path. For an authenticated, disposable demo use instance-local temporary storage for both SQLite and media. Data can disappear on restart or instance replacement. If durable history is required, use one Azure Linux VM with a locally attached managed disk and equivalent authenticated ingress, subject to approval. [App Service filesystem](https://learn.microsoft.com/en-us/azure/app-service/operating-system-functionality), [SQLite WAL](https://www.sqlite.org/wal.html)

## Build and startup

1. Build the Angular production bundle with `npm ci` and `npm run build` in `frontend/`. The build copies the original `frontend/public/optivaryn-demo.mp4` into `frontend/dist/optivaryn/browser/`. Keep that copy in the deployment package so the authenticated app can serve it from `/optivaryn-demo.mp4`.
2. Prepare a deployment package containing `backend/app/`, `backend/scripts/`, `frontend/dist/optivaryn/browser/`, `frontend/dist/optivaryn/3rdpartylicenses.txt`, `deploy/azure/start.sh`, `NOTICE` and `licenses/` at those paths. Copy `backend/requirements.txt` into the package root for Python build automation. Exclude local data, weights, virtual environments, private engineering files, test fixtures and repository metadata.
3. Use the App Service Linux Python 3.12 runtime with build automation enabled (`SCM_DO_BUILD_DURING_DEPLOYMENT=true`). Set the startup command to `bash deploy/azure/start.sh`. The script downloads the pinned model if needed, verifies the checksum and starts one Uvicorn worker. [App Service Python configuration](https://learn.microsoft.com/en-us/azure/app-service/configure-language-python)
4. Configure one instance with autoscale disabled for the demo. Set the following application settings, substituting the actual hostname.

| Setting | Example |
|---|---|
| `OPTIVARYN_ALLOWED_HOSTS` | `your-app.azurewebsites.net` |
| `OPTIVARYN_ALLOWED_ORIGINS` | `https://your-app.azurewebsites.net` |
| `OPTIVARYN_DATA_DIR` | `/tmp/optivaryn-data` |
| `OPTIVARYN_MODELS_DIR` | `/tmp/optivaryn-models` |

The startup script deliberately disables proxy-header trust. The exact HTTPS origin above is explicitly permitted even when the ASGI scheme is HTTP behind TLS termination; a regression test covers that configuration. Do not substitute a wildcard or blindly trust forwarded headers.

The production frontend path defaults to the packaged build. Both temporary paths are dedicated to the app. The model is fetched from its pinned upstream source and is excluded from the package.

## Access and verification

Enable HTTPS Only. Configure App Service Authentication to require Microsoft Entra sign-in for the UI, assets and API. Restrict the application to the approved tenant and specific principals or assigned users. Keep ingress restricted to the approved reviewer audience. The application itself uses a shared data store. [Microsoft Entra authentication configuration](https://learn.microsoft.com/en-us/azure/app-service/configure-authentication-provider-aad)

Before sharing the URL:

- Confirm that unauthenticated and unapproved identities cannot read app or API resources, and that a permitted user can load the interface and call the same-origin API.
- Verify model startup and the full JPEG or PNG workflow, including inference, transformation, save, retrieval, match, mismatch and safe deletion. Measure peak memory and confirm requests remain bounded under concurrent use.
- Check advertised data lifetime across restart or replacement, safe SQLite behaviour on the actual runtime filesystem, and restricted logs. Confirm that configured logging omits upload bodies, tokens and sensitive request data.
- Check HTTPS headers, host and origin policy, media MIME type and range seeking, PWA installation, offline shell, and that API and private images stay outside the service-worker cache.
