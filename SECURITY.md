# Security

## Supported version

This guidance applies to Optivaryn v0.1.0.

## Deployment boundary

The local app binds to loopback and has a shared data store. Host and browser origin checks mitigate browser attacks; they do not authenticate local callers. Other local OS accounts or processes able to reach the loopback port can call the API, including reading and modifying shared records. Run only on a trusted single-user machine, with disposable images; do not expose the port on a shared machine or network. For a hosted demo, enforce HTTPS and authenticate and authorise every visitor at the hosting layer before either the UI or API is reachable. Limit access to specifically authorised people and use disposable demo files. The app uses a single worker and has no per-user authorisation or data separation.

## Data handling

Original uploads preserve their bytes and may retain EXIF location metadata. Optivaryn displays metadata-free previews and streams candidate files into SHA-256 without retaining their content. Experiment and verification records remain in SQLite. On POSIX systems the application sets the data directory to mode 0700. On native Windows, startup applies protected current-user-only filesystem ACLs to the dedicated storage tree, including existing files. Use a trusted local ACL-capable filesystem; do not configure a shared or redirected directory, and do not run concurrent external modifications. Startup fails if restriction fails. The two native Windows ACL regression tests passed; privileged administrators may override filesystem ACLs. Multi-user API authentication is not implemented. Use non-sensitive data only. The service worker caches static application assets and API responses carry a no-store policy.

## Image and file-serving boundaries

The image decoder accepts only JPEG and PNG, after signature validation; image transformations use OpenCV and NumPy rather than Pillow ImageMath. Pillow 13.0.0 is reported affected by CVE-2026-137940 (integer arithmetic in ImageMath). The reported arithmetic path is not used by the image workflow. TIFF is rejected, including with misleading extensions. This is exposure mitigation, not a dependency-level fix; monitor upstream advisories for a patched release.

The frontend build directory is trusted deployment configuration and must be separate from data and model storage. Do not place confidential files in the public build directory or allow untrusted processes to modify it. Static assets and the application shell undergo resolved-path containment checks. Preview requests are bound to their UUID-derived filenames and reject redirected or inconsistent storage paths. The filesystem protections assume dedicated, trusted directories with no concurrent external modifications. These checks do not provide API authentication or per-user isolation.

## Reporting

Share suspected vulnerabilities privately with the repository owner through GitHub private vulnerability reporting if it is enabled. Otherwise, use an existing private contact channel to request a reporting route. Include the affected version, impact and reproducible observations using disposable data. Keep private images, tokens and other sensitive details out of public issues.

Optivaryn has local security checks and automated regression coverage. On 10 December 2026, Azure deployment succeeded and an authorised Microsoft Entra sign-in reached the application through its IP-restricted hosting boundary. Unauthorised identity and API access tests, hosted filesystem behaviour and operational controls still require separate verification. Cloud acceptance is incomplete, including investigation of an unsuccessful image upload. No claim of complete hosted security validation is made.
