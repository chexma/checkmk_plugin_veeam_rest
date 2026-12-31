# CHANGELOG

All notable changes to this project will be documented in this file.

## [Unreleased]

### Added
- "Veeam Job" services report changed job settings, GitHub issue #8: whether the job is
  enabled, runs automatically and encrypts its backups. The settings are stored by the
  service discovery; a deviation is a WARNING, configurable with the new option "State if
  job settings have changed". Existing services are compared only after a new service
  discovery that updates the service parameters. A periodic service discovery that
  updates service parameters automatically also accepts changed settings.
- New service "Veeam SOBR Tier <name> <tier>" with the combined capacity, used and free
  space of all extents of a scale-out repository tier, GitHub issue #7. It uses the rule
  "Veeam Repositories", with the default levels 80%/90%. Run a service discovery to get
  the new services.
- REST API versions 1.3-rev2 (Veeam 13.1) and 1.3-rev3 (Veeam 13.2), GitHub issue #5.
  The agent uses the newest version the server accepts; the new option "REST API
  Version" in the special agent rule overrides it. With 1.3-rev1, jobs and backup
  services disappeared when a newer server had job types unknown to that version.
- Agent backups (Windows/Linux) now get a backup result: since the API has no task
  sessions for them, the result, duration and warning/error message of the job's last
  session are used if the job protects only this computer.
- Backup services report a Suspicious/Infected malware finding on an older restore point
  ("Older restore point malware scan"), not only the status of the latest one.

### Fixed
- **False "Last backup failed" while a backup job is running** (GitHub issue #6): Veeam
  reports `lastRunFailed` for objects of a running job although nothing failed. Until
  the job has finished, the result of its previous run is shown, and a restore point
  created by the current run clears a previous failure.
- **Veeam Security and Compliance Analysis** never got any results: up to 1.3-rev2, the
  API returns them in a different field than the agent read. The service can now go
  WARN for failed best practices.
- **Veeam Repository**: the usage metric is now always
  `veeam_rest_repository_used_percent`. With levels configured (the default) it was
  named `repository_used_percent`, so the perfometer was missing. The history of this
  metric starts anew.
- **Veeam Repository**: object storage without a capacity limit now shows its used space
  instead of "Used: 0%, Capacity: -1.07 GB", and no longer goes CRIT if levels for the
  minimum free space are configured.
- **Veeam SOBR**: enabled capacity and archive tiers are now shown in the details.
- Restore points are attributed to their backup object via the backup chain
  (`backupId`) instead of by name. This fixes missing restore points for Linux agent
  backups (restore point named by IP address) and file backup jobs with several shares
  (restore point names with " Id: <n>" suffix).
- A machine in several backup chains (e.g. primary and Backup Copy job) is merged
  instead of keeping only one chain: newest restore point, failed runs, warnings and
  malware findings of all chains are taken into account.
- Piggyback backup services lost their data when the same machine was backed up by
  several Veeam backup servers (two JSON documents in one section). The records are
  now parsed per line and merged.
- Pagination skipped items when the Veeam server returned fewer items per page than
  requested (`skip` now advances by the number of items actually received).

### Security
- The special agent's cache files are JSON instead of pickle, which can execute code when
  it is loaded. Outside of a Checkmk site, they are in `~/.cache` instead of `/tmp`.
- The password is no longer passed in plain text on the special agent's command line;
  only a reference to the Checkmk password store is passed (`--password-id`).
  `--password` remains available for manual debugging.

### Removed
- PowerShell agent plugin and its Agent Bakery rule. Neither was part of the MKP; the
  special agent covers all sections.

### Changed
- The OAuth2 access token is reused across agent runs and renewed with the refresh
  token instead of logging in with the password on every run. This reduces logins in
  the Veeam audit log. The token is stored (mode 0600) next to the section cache files.
  A token rejected mid-run (HTTP 401) is renewed once and the request retried.

## [0.0.60] - 2026-10-07

### Changed
- MKP packages are now published as GitHub releases
  (https://github.com/chexma/checkmk_plugin_veeam_rest/releases) instead of being
  committed to the repository root.
- Development environment moved to the checkmk-plugin-template devcontainer
  (Checkmk 2.5 Ultimate).

- **Veeam License:** support contract expiration now goes CRITICAL below the
  "Support expiration critical" threshold (default 7 days) and when the support
  contract has expired, like the license expiration. Before, it was WARNING at most.

### Removed
- Unused ruleset "Veeam Backup Tasks" (`veeam_rest_tasks`): its check plugin was
  removed earlier, so rules in it had no effect. `cmk-validate-plugins` reported it.
- Outdated man page of the removed `veeam_rest_tasks` check.

## [0.0.59] - 2026-10-02

### Fixed
- **Duplicate backup objects break piggyback data** (GitHub issues #3, #4): Since VBR 13,
  `/api/v1/backupObjects` can return the same VM more than once when it is part of
  several backup chains (e.g. a primary job and a Backup Copy job). In
  `piggyback-vms` mode this produced two JSON documents in one
  `veeam_rest_vm_backup` section, the parser failed (`Extra data`) and the
  `Veeam Backup` services became stale/vanished. Backup objects are now
  deduplicated by name (case-insensitive), keeping the object with the most restore
  points - both after fetching and again right before output, so cache files written
  by older versions are handled as well.
- **Job name in backup services**: `jobName` was never populated, so `Veeam Backup %s`
  services never showed the owning job. The mapping used a `backupId` field on backup
  objects, which `/api/v1/backupObjects` does not provide (see `BackupObjectModel`).
  The job is now resolved through the `backupId` of the object's latest restore point,
  which also yields `jobType` and `repositoryName` - without any additional API call.
- **Duplicated restore point count**: with restore point thresholds configured, the
  count appeared twice in the service summary
  (`Restore points: 60, Restore points: 60 (warn/crit at 9/10)`). Lower and upper
  levels are now evaluated in a single `check_levels()` call and the count is rendered
  exactly once. The `veeam_rest_backup_restore_points` metric now carries the
  configured levels, so thresholds show up in the graph.
- **Redaction**: `jobName` is added to the redacted fields of the special agent's
  `--redact` mode (it now actually carries data).

### Added
- **Debug Script**: `debug_veeam_api.py --analyze-restore-points <name>` breaks down
  the restore points of a backup object by backup chain (job name, job type
  `[PRIMARY]`/`[COPY]`, repository, count, oldest/newest point, point types) and
  compares the sum against the `restorePointsCount` the check reports. This explains
  why the restore point count of a service can be much higher than the retention
  configured on the backup job. Accepts several names (repeated option or
  comma-separated) and `all` for a server-wide overview of objects that span more than
  one chain. Skips all other tests.

### Documentation
- README/Installation: explain that `restorePointsCount` covers all backup chains of an
  object (primary + backup copy + GFS + leftovers of deleted jobs) and that tape data is
  not exposed by the REST API at all.

## [0.0.58] - 2026-01-23

### Changed
- **Security Compliance Service**: Renamed to `Veeam Security and Compliance Analysis`
- **Security Compliance Check**: Now shows OK with "Security Analyzer has never been run" when no scan has been performed (instead of UNKNOWN)

### Fixed
- Empty security check list `[]` no longer treated as missing data

## [0.0.57] - 2026-01-22

### Added
- **Replicas Monitoring**: New `Veeam Replica %s` service for disaster recovery monitoring
  - New section `replicas` in special agent
  - API endpoint: `/api/v1/replicas`
  - Shows platform (vSphere/Hyper-V), type, and job association
  - Cache interval: 5 minutes (default)

- **Configuration Backup Monitoring**: New `Veeam Config Backup` service
  - New section `config_backup` in special agent
  - API endpoint: `/api/v1/configBackup`
  - CRITICAL if configuration backup is disabled
  - WARN/CRIT thresholds for backup age (default: 7/14 days)
  - Shows encryption status and restore points to keep
  - Cache interval: 1 hour (default)
  - New ruleset "Veeam Configuration Backup" for threshold configuration

- **Security Compliance Monitoring**: New `Veeam Security Compliance` service
  - New section `security` in special agent
  - API endpoint: `/api/v1/securityAnalyzer/bestPractices`
  - Counts passed/failed/suppressed security checks
  - WARN/CRIT thresholds for failed checks (default: 1/5)
  - Lists failed check names in service details
  - Cache interval: 1 hour (default)
  - New ruleset "Veeam Security Compliance" for threshold configuration

### Changed
- Default sections now include all 11 sections (added: replicas, config_backup, security)

### New Files
- `agent_based/veeam_rest_replicas.py`
- `agent_based/veeam_rest_config_backup.py`
- `agent_based/veeam_rest_security.py`

## [0.0.56] - 2026-01-22

### Added
- **TypedDict Type Hints**: Added 8 TypedDicts to `lib.py` for better IDE support
  - `SessionProgress`, `RestorePointData`, `WarningInfo`, `TaskData`
  - `JobData`, `RepositoryData`, `ProxyData`, `BackupObjectData`
- **Section Type Aliases**: Added `JobSection`, `RepositorySection`, `ProxySection`, `BackupObjectSection`

### Improved
- **Docstrings**: Enhanced documentation for complex functions in special agent
  - `_get_paginated()`: Pagination logic explained
  - `enrich_job_data()`: Age calculation documented
  - `enrich_task_data()`: Duration parsing and limitations
  - `enrich_backup_objects()`: Performance optimization and bulk matching

## [0.0.55] - 2026-01-22

### Fixed
- **Backup Age Threshold**: Fixed `TypeError: Incorrect level parameters` error
  - Use correct `("fixed", (warn, crit))` format for `check_levels()` levels_upper
  - Convert backup age thresholds from hours (config) to seconds (comparison)

## [0.0.54] - 2026-01-22

### Changed
- **Default Sections**: All 8 sections now enabled by default (previously only jobs, repositories, proxies)
  - Added: managed_servers, license, server, scaleout_repositories, wan_accelerators
- **Consistent Naming**: Aligned cache interval titles with section selection titles
  - "Jobs" → "Backup Jobs"
  - "License" → "License Information"
  - "Server Info" → "Backup Server Information"

## [0.0.53] - 2026-01-22

### Changed
- **Major Code Refactoring**: Consolidated duplicate code across check plugins
  - Parse functions: Added shared `parse_json_section()` to lib.py, used by all 6 check plugins
  - Backup logic: Added `yield_backup_metrics()` to lib.py with ~160 lines of shared check logic
  - Added `get_malware_state()` helper for malware status mapping
  - **Code reduction**: ~320 lines of duplicate code eliminated

### Performance
- **O(1) Item Lookup**: All check plugins now use dict-based sections instead of list iteration
  - Parse functions convert JSON lists to dicts keyed by item name
  - Check functions use direct dict lookup instead of O(n) loops
  - Improves performance for environments with many items

### Files Changed
- `lib.py`: +`parse_json_section()`, +`get_malware_state()`, +`yield_backup_metrics()`
- `veeam_rest_backup_objects.py`: 302 → 137 lines (55% reduction)
- `veeam_rest_vm_backup.py`: 275 → 116 lines (58% reduction)
- All 6 other check plugins: Dict-based sections with O(1) lookup

## [0.0.52] - 2026-01-22

### Fixed
- **Restore Points Threshold Check**: Fixed `TypeError: Incorrect level parameters` error
  - Use correct `("fixed", (warn, crit))` format for `check_levels()` levels_lower/upper
  - Affects both `veeam_rest_backup_objects.py` and `veeam_rest_vm_backup.py`

## [0.0.51] - 2026-01-22

### Changed
- **Unified Data Filter**: Merged `--restore-points-days` into `--session-age` parameter
  - Now one parameter controls both task sessions AND restore points age filter
  - Renamed GUI field to "Fetch Data From Last" for clarity
  - Simplifies configuration: set based on backup frequency (24h daily, 7d weekly)
  - Performance benefit: shorter lookback = faster API response

### Removed
- `--restore-points-days` CLI argument (now uses `--session-age` for both)
- "Restore Points Age (Days)" GUI option (merged into "Fetch Data From Last")

## [0.0.50] - 2026-01-22

### Changed
- **Optimized Cache Defaults**: Adjusted default cache intervals for better performance
  - `jobs`: 5 min → **30 min** (backups run hourly/daily)
  - `backup_objects`: 5 min → **30 min** (slow API ~6s, backups run hourly/daily)
  - `repositories`: 30 min → **5 min** (fast API 130ms)
  - `proxies`: 1 hour → **5 min** (fast API 59ms)
  - `scaleout_repositories`: 30 min → **5 min** (fast API 61ms)
  - `wan_accelerators`: 1 hour → **5 min** (fast API 2ms)
  - Effect: 29 of 30 checks use cache, typical runtime ~0.5s instead of ~8.5s

## [0.0.49] - 2026-01-22

### Removed
- **Special Agent Ruleset Cleanup**: Removed all malware-related GUI options
  - Removed "Malware Detection Events" from sections
  - Removed "Malware Services" mode selector
  - Removed "Malware Events" cache interval
  - Renamed "Maximum Task/Malware Event Age" to "Maximum Task Session Age"

## [0.0.48] - 2026-01-22

### Changed
- **Malware Status Simplification**: Replaced separate malware events with integrated backup malware status
  - Malware status now shown directly in Veeam Backup services: `Malware scan: Clean`
  - Status comes from `latestRestorePoint.malwareStatus` field (no extra API call)
  - Configurable state mapping via new `malware_status_states` parameter in Veeam Backup ruleset
  - Defaults: Clean=OK, Infected=CRIT, Suspicious=WARN, NotScanned=WARN

### Removed
- **Malware Events Plugin**: Removed `veeam_rest_malware_events.py` check plugin
- **Malware Events API**: Removed `/api/v1/malwareDetection/events` API calls from agent
- **--malware-mode Option**: Removed from special agent (no longer needed)
- **Malware Events Section**: Removed `malware_events` and `malware_combined` cache sections
- **Debug Script**: Removed malware events endpoint test

### Added
- **Last Run/Next Run in Jobs**: Added formatted dates to job service details
  - Format: DD.MM.YYYY HH:MM:SS (e.g., "22.01.2026 14:30:00")
  - Shown in service details for scheduled jobs

## [0.0.47] - 2026-01-22

### Fixed
- **Critical: Backup Objects Filter**: Fixed filter that removed ALL backup objects
  - The `backupId` field doesn't exist in `/api/v1/backupObjects` API response
  - Changed filter to use name prefix "outdated_" instead
  - This restores all backup object services that disappeared in 0.0.44/0.0.45

### Changed
- **Piggyback Hostname**: Removed automatic lowercase conversion
  - Hostnames now keep original case, only spaces are replaced with underscores
  - Example: `SERVER-01` instead of `server-01`

## [0.0.46] - 2026-01-21

### Added
- **Restore Points Thresholds**: New parameters for Veeam Backup services
  - `restore_points_min_warn` / `restore_points_min_crit`: Alert if restore points below threshold
  - `restore_points_max_warn` / `restore_points_max_crit`: Alert if restore points exceed threshold
  - Useful for detecting backup retention issues or missing backups
  - Applies to both piggyback and server-side backup services
- **Restore Points Metric**: Added `veeam_rest_backup_restore_points` metric to piggyback services

## [0.0.45] - 2026-01-21

### Added
- **Caching for Backup Objects**: Added caching for `backup_objects` section (5 minutes default)
  - Caches the enriched backup objects data (including restore points and task sessions)
  - Reduces API load significantly in large environments
  - Previously backup objects were fetched fresh on every agent run
  - Cache can be disabled with `--no-cache` flag

## [0.0.44] - 2026-01-21

### Fixed
- **Filter Orphaned Backup Objects**: Exclude "outdated_" backup objects from discovery
  - Objects without `backupId` are now filtered out (orphaned/old backups)
  - These objects had `restorePointsCount > 0` but no active job association
  - Prevents "Veeam Backup outdated_*" services from being created

## [0.0.43] - 2026-01-21

### Fixed
- **Performance: Task Sessions Filter**: Fixed slow task session fetching for warning detection
  - Task sessions now filtered by `createdAfterFilter` parameter (uses `--session-age` setting)
  - Previously fetched ALL task sessions which caused major slowdowns in large environments
  - Example: 50,000 task sessions → ~500 (24h filter) = ~100x faster

### Added
- **Debug Script**: New warning detection test section
  - Shows jobs with Warning/Failed status
  - Tests task sessions performance (filtered vs unfiltered)
  - Lists VMs with warning/failed task results
  - Helps diagnose warning detection issues

## [0.0.42] - 2026-01-21

### Fixed
- **VM-specific Job Warnings/Errors**: Fixed warning detection to use task sessions instead of session logs
  - Session logs don't contain per-VM warning details in a parseable format
  - Now uses task sessions API (`/api/v1/taskSessions`) to find VMs with Warning/Failed results
  - Correctly matches task sessions to their parent job session
  - VMs with warning/failed task results now properly show WARNING/CRITICAL state

## [0.0.41] - 2026-01-21

### Added
- **VM-specific Job Warnings/Errors**: Backup services now show issues from job session logs
  - Fetches session logs for jobs with Warning or Failed result
  - Only affected VMs show WARNING/CRITICAL (e.g., VSS writer failures)
  - Warning jobs → WARN state, Failed jobs → CRIT state
  - Full error message displayed in service details
  - New API method: `get_session_logs()` using `/api/v1/sessions/{id}/logs`

## [0.0.40] - 2026-01-21

### Changed
- **Malware Events Service Output**: Moved detailed file location info to service details
  - Summary now shows only: event type, severity, source, age
  - Full details (file paths, detected patterns) visible in service details view
  - Improves readability in service lists

## [0.0.39] - 2026-01-21

### Fixed
- **Malware Events Detection**: Fixed machine name extraction using `displayName` instead of `name`
  - API returns machine names in `displayName` field, not `name`
  - Previously all events were grouped under "Unknown" instead of actual machine names
- **Duplicate Section Output**: Fixed duplicate `<<<veeam_rest_malware_events>>>` section when both `malware_events` section and `malware_mode` are enabled
  - Now only outputs enriched malware data when `malware_mode` is set
  - Prevents parser conflicts from two sections with same name

## [0.0.38] - 2026-01-21

### Changed
- **Renamed Option**: "Maximum Session/Task Age" → "Maximum Task/Malware Event Age"
  - Clarifies that this filters task sessions (for backup metrics) and malware events
  - Sessions section was removed in 0.0.33, name was outdated

## [0.0.37] - 2026-01-21

### Changed
- **Major Performance Fix**: Optimized `get_backup_objects_with_job_info()` function
  - Now uses bulk endpoints instead of per-backup API calls
  - **Before**: 35 API calls (1 + 34 per backup), ~34-340 seconds
  - **After**: 2 API calls, ~1-2 seconds
  - Uses `/api/v1/backupObjects` bulk endpoint + `/api/v1/backups` for job mapping
  - Joins data in Python instead of making individual API calls per backup

## [0.0.36] - 2026-01-21

### Added
- **Restore Points Time Filter**: New `--restore-points-days` parameter (default: 7 days)
  - Filters restore points by creation time using `createdAfterFilter` API parameter
  - Dramatically improves performance in large environments
  - **Example**: 12,709 restore points → 2,765 restore points (~78% reduction)
  - **Time saved**: 104 seconds → 6 seconds (~94% faster)
  - Configurable via GUI: "Restore Points Age (Days)" in special agent settings
  - Set to 0 to disable filtering (not recommended for large environments)

### Changed
- **Debug Script**: Updated `debug_veeam_api.py` with restore points filter
  - New `--restore-points-days` CLI option
  - Performance test now uses filtered bulk API call
  - Shows filter timestamp in output

## [0.0.35] - 2026-01-20

### Changed
- **Major Performance Optimization**: Bulk restore point fetching
  - New `get_all_restore_points()` API method fetches ALL restore points in 1-5 calls
  - Replaces ~500 individual `get_object_restore_points()` calls per VM
  - Matching by object name in Python instead of per-object API calls
  - **Result: ~495 fewer API calls, ~50 seconds faster for 500 VMs**
- **Performance Optimization**: Deduplicated backup object enrichment
  - `enrich_backup_objects()` now called only once when both backup_mode and malware_mode are enabled
  - Prevents duplicate restore point fetching when both modes active

## [0.0.34] - 2026-01-20

### Added
- **Caching for Malware Services**: Added caching for `--malware-mode` (Attach to Hosts/Backup Server)
  - Combined malware data now cached for 5 minutes (default)
  - Reduces API load when malware services are enabled
  - New cache key `malware_combined` for enriched malware data

## [0.0.33] - 2026-01-20

### Added
- **Installation Guide**: New `installation.md` with step-by-step setup instructions
  - Prerequisites and Veeam REST API configuration
  - Password store usage recommendation for secure credential storage
  - Troubleshooting section for common issues
  - Upgrade and uninstall instructions

### Removed
- **Removed unused sections**: `tasks` and `sessions` sections removed from GUI
  - These sections output data but no check plugin consumed them
  - Task data is still fetched internally for backup object enrichment
  - Simplifies configuration by removing non-functional options

## [0.0.32] - 2026-01-20

### Changed
- **Dropdown Menus for Service Output**: Replaced checkbox options with dropdown menus for cleaner configuration
  - New `backup_mode` dropdown with options: Disabled, Attach to Hosts, Attach to Backup Server
  - New `malware_mode` dropdown with options: Disabled, Attach to Hosts, Attach to Backup Server
  - Only one option can be selected at a time (mutually exclusive)
  - Default is "Disabled" for both dropdowns
- **New CLI Arguments**: Replaced `--piggyback-vms`, `--backup-objects`, `--piggyback-malware` with:
  - `--backup-mode` (choices: piggyback-vms, backup-server)
  - `--malware-mode` (choices: piggyback-hosts, backup-server)
- **Consolidated Malware Monitoring**: Combined malware data sources for unified monitoring
  - Malware events service now shows both: detection events AND backup scan status (malwareStatus)
  - Removed malware status display from backup services (Veeam Backup <object>)
  - Moved `malware_status_states` ruleset parameter from "Veeam Backup" to "Veeam Malware Events"
  - Agent enriches malware events with restore point malware status for combined view

## [0.0.31] - 2026-01-20

### Added
- **Job Name in Backup Services**: Backup object services now display which backup job they belong to
  - Service summary shows "Job: <job_name>" for both server and piggyback services
  - New API method fetches backup objects per backup to get job association
  - Works for VM backups, agent backups, and all other backup types

### Changed
- **Unified Backup Services**: Piggyback and server-side backup services are now consistent
  - Piggyback service renamed from "Veeam Backup" to "Veeam Backup <object_name>"
  - Both service types now use the same ruleset "Veeam Backup (VM/Object)"
  - Only one rule needed to configure both piggyback and server services
  - Old rulesets "Veeam VM Backup (Piggyback)" and "Veeam Backup Objects (Server)" removed

### Fixed
- **Malware Events Piggyback**: Fixed output format for piggyback malware events
  - Was outputting dict format instead of list format expected by parser
  - Piggyback malware services now work correctly
- **Orphaned Backup Objects**: VMs removed from backup jobs no longer create services
  - Objects with `restorePointsCount == 0` are now filtered out
  - Prevents "No restore points" WARN services for VMs no longer being backed up

## [0.0.30] - 2026-01-20

### Added
- **Piggyback for Malware Events**: New `--piggyback-malware` option to attach malware events to affected hosts
  - Services created on the affected hosts instead of the Veeam server
  - New GUI option "Create Piggyback Data for Malware Events"
  - Can be used together with `malware_events` section (both server and piggyback)

## [0.0.29] - 2026-01-20

### Added
- **Malware Detection Events Section**: New `malware_events` section to monitor Veeam's malware detection events
  - Shows which machines have been flagged as suspicious/infected
  - Tracks confirmed false positives (marked as clean)
  - New check plugin `veeam_rest_malware_events` with service "Veeam Malware <machine>"
  - Displays event details: type, severity, source, detection time
  - Metrics: total events, active events, false positives
- New API endpoint: `/api/v1/malwareDetection/events`

## [0.0.28] - 2026-01-20

### Added
- **Configurable Malware Status**: Malware scan results can now be mapped to custom monitoring states via rulesets
  - New ruleset "Veeam VM Backup (Piggyback)" for piggyback services
  - New ruleset "Veeam Backup Objects (Server)" for server services
- New default behavior for malware status:
  - `Suspicious` → WARNING (previously OK)
  - `NotScanned` → WARNING (previously no output)
  - `Infected` → CRITICAL (unchanged)
  - `Clean` → OK (unchanged)

## [0.0.27] - 2026-01-20

### Added
- **Backup Objects on Server**: New `--backup-objects` option to create per-object backup services directly on the Veeam server
  - Alternative to piggyback mode for environments where piggyback is not suitable
  - New check plugin `veeam_rest_backup_objects` with service name "Veeam Backup <object_name>"
  - Both options can be used simultaneously (piggyback AND server services)
- New GUI option "Create Backup Object Services on Server" in special agent configuration
- Additional metrics for backup objects:
  - `veeam_rest_backup_restore_points` - number of restore points
  - `veeam_rest_backup_avg_speed` - average backup speed
  - `veeam_rest_backup_total_size` - total size from progress
  - `veeam_rest_backup_backup_size` - backup size from restore point
  - `veeam_rest_backup_data_size` - data size from restore point

## [0.0.26] - 2026-01-20

### Fixed
- Added missing `check_parameters.py` to MKP manifest (fixes "static_checks:veeam_rest_license" error)

## [0.0.25] - 2026-01-19

### Added
- **Hybrid piggyback enrichment**: VM backups now include task data with richer metrics
  - Duration, processing speed, bottleneck info from task sessions
  - Additional size metrics (read size, transferred size, processed size)
  - Agent backups continue to work with backupObjects data only

## [0.0.24] - 2026-01-15

### Added
- Added `HyperVReplica` job type mapping for Hyper-V replication jobs

## [0.0.23] - 2026-01-15

### Changed
- **Piggyback now uses backupObjects API**: Switched from taskSessions to backupObjects endpoint
  - Works for ALL backup types (VMs AND Agent Backups)
  - Previously only VM backups generated piggyback data
- New fields available in backup status:
  - `lastRunFailed` - determines backup success/failure
  - `restorePointsCount` - number of available restore points
  - `type` and `platformName` - backup object type info
  - `originalSize` - size from latest restore point
  - `malwareStatus` - malware scan result from restore point

### Fixed
- Piggyback data now generated for Windows/Linux Agent Backups (not just VM backups)

## [0.0.22] - 2026-01-15

### Added
- **Piggyback support for VM backups**: New `--piggyback-vms` option attaches backup status to monitored VMs instead of creating services on the Veeam server
- New check plugin `veeam_rest_vm_backup` for processing piggyback backup data
- New ruleset option "Create Piggyback Data for VM Backups" in special agent configuration

### Changed
- Removed "tasks" from default sections (use piggyback instead for VM-level monitoring)
- Tasks section marked as legacy in ruleset UI

### Removed
- Removed `veeam_rest_tasks` check plugin (replaced by piggyback mechanism)

## [0.0.21] - 2026-01-15

### Added
- Documented limitation: Task sessions not available for Agent Backups (Windows/Linux)
- Added workaround guidance to use Job services instead of Task services for agent backups

## [0.0.20] - 2026-01-15

### Fixed
- Fixed speed metric parsing for Veeam API responses without `/s` suffix
- API returns `"131,9 MB"` instead of `"131,9 MB/s"` - parser now handles both formats
- Speed values now correctly display as MB/s or GB/s instead of B/s

## [0.0.19] - 2026-01-15

### Changed
- Renamed all metrics with `veeam_rest_` prefix to avoid naming conflicts with Checkmk core metrics
- Affected metrics:
  - Repository: `veeam_rest_repository_capacity`, `veeam_rest_repository_used`, `veeam_rest_repository_free`, `veeam_rest_repository_used_percent`
  - Jobs: `veeam_rest_job_duration`, `veeam_rest_job_size_processed`, `veeam_rest_job_size_read`, `veeam_rest_job_size_transferred`, `veeam_rest_job_speed`
  - Tasks: `veeam_rest_backup_age`, `veeam_rest_backup_duration`, `veeam_rest_backup_size_processed`, `veeam_rest_backup_size_read`, `veeam_rest_backup_size_transferred`, `veeam_rest_backup_speed`
  - License: `veeam_rest_license_days_remaining`, `veeam_rest_support_days_remaining`, `veeam_rest_license_instances_used`, `veeam_rest_license_instances_licensed`, `veeam_rest_license_instances_usage_percent`, `veeam_rest_license_sockets_used`, `veeam_rest_license_sockets_licensed`, `veeam_rest_license_capacity_used_tb`, `veeam_rest_license_capacity_licensed_tb`
  - WAN Accelerators: `veeam_rest_wan_accelerator_cache_size`, `veeam_rest_wan_accelerator_streams`

### Fixed
- Resolved metric naming conflict during Checkmk upgrade where `backup_age`, `backup_duration`, `job_duration` were already defined in Checkmk core

## [0.0.18] - 2026-01-15

### Changed
- Moved all helper functions to shared `lib.py`:
  - `parse_rate_to_bytes_per_second()` - rate string parsing
  - `parse_duration_to_seconds()` - duration string parsing
  - `format_duration_hms()` - duration formatting
- Jobs and Tasks checks now import all helpers from shared library

## [0.0.17] - 2026-01-15

### Changed
- Refactored shared helper functions to `lib.py` (DRY principle)
- `parse_rate_to_bytes_per_second()` now in shared library
- Jobs and Tasks checks import from `cmk_addons.plugins.veeam_rest.lib`

## [0.0.16] - 2026-01-15

### Added
- Backup speed metric (`backup_speed`) for Tasks/Backup services
- New "Veeam Backup Speed" graph for per-VM backup throughput
- Speed metric parsing for Tasks (same as Jobs)

## [0.0.15] - 2026-01-15

### Added
- Known Limitations section in README about REST API RBAC issues
- Documentation of Veeam's predefined roles limitations for monitoring
- Link to Veeam forum discussion about RBAC improvements

## [0.0.14] - 2026-01-13

### Removed
- Partial failure handling code from special agent
- `<<<veeam_rest_errors>>>` section output
- Let Checkmk handle missing sections natively

## [0.0.13] - 2026-01-13

### Added
- Contributors section in README
- Credit to [47k](https://github.com/47k) for extensive testing

## [0.0.12] - 2026-01-13

### Added
- Speed display in Job details (from API's `processingRate` field)
- Job processing speed metric (`job_speed`) for graphing
- New "Veeam Job Speed" graph showing backup throughput over time

### Changed
- Improved "Task not found" error message to indicate session age filtering
- Rate string parsing supports European decimal format (e.g., "1,1 GB/s")

## [0.0.11] - 2026-01-13

### Added
- Per-section caching to reduce API load
- Configurable cache intervals via GUI (Setup > Agents > Other integrations)
- `--cached-sections` and `--no-cache` CLI arguments
- Cache files stored in Checkmk tmp directory

### Cache Defaults
- Jobs: 5 minutes
- Tasks: 1 minute
- Sessions: 5 minutes
- Repositories: 30 minutes
- Proxies: 1 hour
- Managed Servers: 1 hour
- License: 24 hours
- Server Info: 24 hours
- Scale-Out Repositories: 30 minutes
- WAN Accelerators: 1 hour

## [0.0.10] - 2026-01-13

### Fixed
- License and Server rulesets now use HostCondition() for singleton services
- Fixes "rule does not match" display in Checkmk UI for Veeam License and Veeam Backup Server rules

## [0.0.9] - 2026-01-13

### Fixed
- Repository usage calculation now uses `capacity - free` instead of `usedSpaceGB` from API
- Fixes incorrect >100% usage display when Veeam reports logical data size instead of actual disk usage

## [0.0.8] - 2026-01-12

### Added
- Comprehensive README documentation with metrics and graphs tables
- Service output examples in documentation
- Default sections information and configuration guidance
- `--sections` CLI option documentation

### Changed
- Updated feature descriptions (jobs with duration & processed data display)
- Enhanced service descriptions with threshold display information
- Updated requirements to specify Veeam 13+ compatibility

## [0.0.7] - 2026-01-10

### Changed
- Removed old packages

### Added
- Performance data for jobs

## [0.0.5] - 2026-01-08

### Added
- Duration and processed metrics for jobs
- First implementation of localhost special agent

## [0.0.4] - 2026-01-08

### Added
- Localhost special agent concept

## [0.0.3] - 2026-01-02

### Changed
- Enhanced logging
- Removed unnecessary hostname option
- Updated README

### Removed
- Removed pyproject.toml and swagger.json from tracking

## [0.0.1] - 2025-11-28

### Added
- Initial release
- First alpha version
