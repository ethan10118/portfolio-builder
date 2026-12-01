# Changelog

## 1.4.0

Production preparation for a single-instance portfolio demonstration:

- Added an explicit Waitress launch entry point, production configuration checks, persistent runtime-directory support and stronger HTTP defaults.
- Added bounded request/concurrency controls and a smaller public simulation budget while retaining the engine's calculation rules.
- Bounded cache growth and documented optional source access. Yahoo and FRED are disabled by default in the public deployment configuration; the local workflow remains available.
- Load independent Yahoo price/profile requests with at most three concurrent calls, and coalesce matching cache misses. Fetch the compressed chart library on demand so the editor opens first.
- Bound total saved-portfolio storage while keeping existing records editable and deletable at capacity. Saved settings remain associated with the same browser workspace.
- Added a Render blueprint, Python 3.12 runtime selection and automated Python/JavaScript checks.
- Reconciled version labels and restored deployment, API, architecture, audit and CSV documentation.

This release prepares files for review and deployment. It does not itself publish the website or grant market-data redistribution rights. The existing accounting, benchmark and block-bootstrap methods remain documented in `METHODOLOGY.md`.
