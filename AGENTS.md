# Repository instructions

- This is a public transfer and research workbench for ALFWorld, Search-QA (Search-R1), and WebShop.
- Preserve the pinned `third_party/` snapshots. Put adaptations in `workbench/`, `src/`, or explicit runtime copies, and retain source hashes and notices.
- Keep large datasets, model weights, credentials, local paths and run outputs outside ordinary Git history. Public release assets need provenance, byte sizes, SHA-256 checksums and compatible licenses.
- Treat source fidelity, complete asset acquisition, environment interaction, offline installation and scientific evaluation as separate statuses. A smoke test does not establish model performance.
- Keep benchmark identities, full/preview catalogs, all dataset splits, prompts and scoring rules explicit. Full WebShop is the default for research; the 1,000-product catalog is a diagnostic fixture.
- For changes to transfer or verification code, run the relevant integrity tests and committed-source check. Runtime changes require an appropriate real interaction check.
- Record substantive environment preparation and experiment facts in `experiments/`, with raw evidence links under `evidence/`. Formal experiments must freeze model, algorithm, data, split, seed and code revision.
- Do not delete user files without confirmation. Preserve mismatched files and report conflicts.
