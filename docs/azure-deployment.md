# Preparing an authenticated Azure demo

Optivaryn has been verified on local Linux. This configuration targets Linux App Service with a single Python 3.12 worker.

On 10 December 2026, Optivaryn v0.1.0 was successfully deployed to Azure App Service (Linux, Python 3.12, Basic B1, South Africa North). An authorised Microsoft Entra sign-in reached the live interface, which reported the YOLOX-S model loaded. The hosted demonstration is access-restricted and available by arrangement. Cloud acceptance testing is in progress: an image upload attempt was unsuccessful; the cause is not yet established. Full hosted workflow, negative access, playback and resource testing remain outstanding.

The deployed source is commit `e97ca27`. The [Verify Optivaryn workflow](https://github.com/Jeneane-jvv/optivaryn/actions/runs/48418115342) passed on that commit. Negative access tests, filesystem semantics, playback and performance remain to be verified on Azure.

## Capacity and storage

The largest local test used approximately 866 MB peak resident memory with a 6000 × 6000 image. Basic B1 (1.75 GB) is the tier used for the initial restricted Azure demonstration; successful startup does not establish adequate memory headroom under load. A load check under App Service and current regional pricing remain relevant. B2 (3.5 GB) provides more memory if the measured headroom is insufficient. Obtain a quote for one instance in the actual deployment region and billing currency, including any logging or transfer costs, before selecting a plan. [Linux App Service pricing](https://azure.microsoft.com/en-us/pricing/details/app-service/linux/)

SQLite uses WAL and needs reliable local locking and shared memory. App Service's persistent content share must be kept outside the SQLite data path. For an authenticated, disposable demo use instance-local temporary storage for both SQLite and media. Data can disappear on restart or instance replacement. If durable history is required, use one Azure Linux VM with a locally attached managed disk and equivalent authenticated ingress, subject to approval. [App Service filesystem](https://learn.microsoft.com/en-us/azure/app-service/operating-system-functionality), [SQLite WAL](https://www.sqlite.org/wal.html)

## Build and startup

1. Check out the reviewed release commit with a clean working tree. Git attributes enforce LF line endings for shell scripts on Windows and Linux. Build the Angular production bundle with `npm ci` and `npm run build` in `frontend/`. The build copies the original `frontend/public/optivaryn-demo.mp4` into `frontend/dist/optivaryn/browser/`.
2. From the repository root, run `python deploy/azure/package.py <output-zip-outside-repository>` using Python 3.12. For example, in Windows PowerShell with the project's virtual environment: `.\.venv\Scripts\python.exe deploy/azure/package.py "$env:TEMP\optivaryn-release.zip"` (choose an unused ZIP filename). The packager exports committed backend source, startup script, requirements and licences, and includes the built frontend and its licences. It verifies canonical Linux paths, required files, shell line endings, original video bytes and ZIP integrity. Do not use Windows Compress-Archive for the deployment ZIP. Local data, weights, virtual environments, private engineering files, test fixtures and repository metadata are excluded. The frontend must be freshly built from the reviewed commit.
3. Use the App Service Linux Python 3.12 runtime with build automation enabled (`SCM_DO_BUILD_DURING_DEPLOYMENT=true`). Do not enable `WEBSITE_RUN_FROM_PACKAGE` with Oryx build automation. Set the startup command to `bash "$APP_PATH/deploy/azure/start.sh"`. Oryx sets `APP_PATH` to the extracted application directory. The script downloads the pinned model if needed, verifies the checksum and starts one Uvicorn worker. [App Service Python configuration](https://learn.microsoft.com/en-us/azure/app-service/configure-language-python)
4. Configure one instance with autoscale disabled for the demo. Set the following application settings, substituting the actual hostname.

| Setting | Example |
|---|---|
| `OPTIVARYN_ALLOWED_HOSTS` | `your-app.azurewebsites.net` |
| `OPTIVARYN_ALLOWED_ORIGINS` | `https://your-app.azurewebsites.net` |
| `OPTIVARYN_DATA_DIR` | `/tmp/optivaryn-data` |
| `OPTIVARYN_MODELS_DIR` | `/tmp/optivaryn-models` |

The startup script deliberately disables proxy-header trust. The exact HTTPS origin above is explicitly permitted even when the ASGI scheme is HTTP behind TLS termination; a regression test covers that configuration. Do not substitute a wildcard or blindly trust forwarded headers.

The production frontend path defaults to the packaged build. Both temporary paths are dedicated to the app. The model is fetched from its pinned upstream source and is excluded from the package.

## Verification and deployment

The Verify Optivaryn workflow builds and packages on Windows and Linux. On Linux it also installs the pinned runtime dependencies and starts the extracted ZIP with the production startup command, verifying the loaded model, frontend and video range response. Run the same smoke test on Linux with `python deploy/azure/smoke_test.py <output-zip>` after installing `backend/requirements.txt`. CI verifies a Linux process, not the Azure platform itself.

Only deploy a reviewed commit after verification succeeds. Sign in with Azure CLI and select the intended subscription, then use `az webapp deploy --resource-group <group> --name <app> --src-path <output-zip> --type zip --clean true --restart true`. Check the target app name before using clean deployment. Keep basic publishing credentials disabled. [ZIP deployment](https://learn.microsoft.com/en-us/azure/app-service/deploy-zip)

If startup fails, inspect `az webapp log startup list` and `az webapp log startup show` for the specific app and latest failed instance; compare timestamps. Check the Oryx deployment log and archive contents through the authenticated SCM endpoint. Do not treat a successful build or an old successful startup as evidence of current readiness.

## Access and verification

Enable HTTPS Only. Configure App Service Authentication to require Microsoft Entra sign-in for the UI, assets and API. Restrict the application to the approved tenant and specific principals or assigned users. Keep ingress restricted to the approved reviewer audience. For an internet-based test machine, allow its actual public egress IPv4 address with a /32 rule, not its private LAN address (such as 192.168.x.x). Confirm the address from the test machine and account for VPN/proxy or ISP address changes. Keep the unmatched action Deny for IP-restricted tests. Configure the SCM endpoint separately if reviewer network access is broadened; keep SCM limited to authorised deployment access. The application itself uses a shared data store. [Microsoft Entra authentication configuration](https://learn.microsoft.com/en-us/azure/app-service/configure-authentication-provider-aad), [Access restrictions](https://learn.microsoft.com/en-us/azure/app-service/app-service-ip-restrictions)

Before sharing the URL:

- Confirm that unauthenticated and unapproved identities cannot read app or API resources, and that a permitted user can load the interface and call the same-origin API.
- Verify model startup and the full JPEG or PNG workflow, including inference, transformation, save, retrieval, match, mismatch and safe deletion. Measure peak memory and confirm requests remain bounded under concurrent use.
- Check advertised data lifetime across restart or replacement, safe SQLite behaviour on the actual runtime filesystem, and restricted logs. Confirm that configured logging omits upload bodies, tokens and sensitive request data.
- Check HTTPS headers, host and origin policy, media MIME type and range seeking, PWA installation, offline shell, and that API and private images stay outside the service-worker cache.
