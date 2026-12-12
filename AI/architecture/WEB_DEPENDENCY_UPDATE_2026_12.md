# December 2026 web dependency update

The grouped web update keeps the application on Next.js 16 and upgrades the
Redocly CLI used by `make contract-check`. This CLI no longer accepts
`--disableGoogleFont` and no longer loads Google Fonts. Use `--inlineBundle`
so the generated `tmp/openapi-v1.html` includes the viewer and can still be
read offline. The document is a local build artifact. It is not part of the
production JavaScript bundle.

The OpenAPI contract and generated TypeScript client remain unchanged. Validate
with a frozen installation, the normal contract, frontend, build and browser
checks, and confirm the generated HTML has no remote script sources. To roll
back, restore the web manifest and workspace lockfile together.

The lockfile aligns the transitive TypeScript ESLint packages with parser
8.75.0. This removes a second parser and its minimatch 10.2.6 dependency.
Playwright stays at 1.64.1 after two runs with 1.65.2 reported Firefox page
crashes in the full-stack journeys. Recheck that upgrade separately against
all five browser profiles with the existing accessibility and focus checks.
