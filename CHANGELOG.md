# Changelog

DwarfStar Q4 versions are independent of DwarfStar's and are never compared with them.

## 0.1.0 (M0: isolation), 2026-12-06

DwarfStar Q4 derived from DwarfStar v1.1.1 (`7645db7`, see docs/PROVENANCE.md) and made unable to write to or modify
production DwarfStar:

* New product identity: `DwarfStar Q4.app`, bundle `local.dwarfstar-q4.workstation`, executable `DwarfStarQ4`, Python
  package `dsq4`, CLI `bin/dsq4`, environment `DSQ4_*`, ports 8130/8138/8139.
* Own roots (`~/AI/DwarfStar-Q4`, `~/Library/{Application Support,Caches,Logs}/DwarfStar-Q4`). Any overlap with a
  production root is refused, and inherited `DWARFSTAR_*` variables are removed and ignored.
* Disjoint namespaces for Zed entries (`Q4 · `), agent session folders (`.omp-dsq4-*`) and backups (`product:
  dwarfstar-q4`). Each product refuses the other's backups.
* Q4's own pinned Oh My Pi 18.4.5 copy in `<assets>/Tools/omp`, with provenance and integrity checks. The global install
  production patched is never written.
* The runtime guard names production DwarfStar when it holds a model, and watches production's ports.
* One-model catalog: Qwen4-35B-A3B (not installed), one planned profile, no draft, no vision, no capabilities claimed.
  Splash 1.7.7-m1 (`cfffd2a`) is pinned as the intended runtime, not installed.
* Setup is Q4-only and idempotent: no Zed writes, no downloads, no global installer. The doctor gains an Isolation group
  and an "expected: not installed" level.
* Removed DwarfStar-only material: the Scope/Swift/Cyber catalog, research history and benchmarks, the Splash 1.6.1
  patches and build scripts, storage migrations, and live validators bound to production's ports.
* `tests/test_isolation.py`: paths and environment, ports, process guard, Zed, sessions, backups, runtime locations, app
  identity, git and catalog. Where the production checkout exists, it runs production's own code read-only against
  temporary roots.
