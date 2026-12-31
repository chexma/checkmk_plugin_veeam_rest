#!/usr/bin/env python3
"""
Shared utility functions for Veeam REST monitoring plugin.
"""

import json
from collections.abc import Mapping
from typing import Any, TypedDict

from cmk.agent_based.v2 import (
    CheckResult,
    Metric,
    Result,
    State,
    StringTable,
    check_levels,
    render,
)

# =============================================================================
# TYPE DEFINITIONS
# =============================================================================


class SessionProgress(TypedDict, total=False):
    """Progress data from backup sessions and tasks."""

    duration: str  # "HH:MM:SS" or "D.HH:MM:SS"
    bottleneck: str  # Source, Proxy, Network, Target, Unknown
    processedSize: int
    readSize: int
    transferredSize: int
    processingRate: str  # "1.1 GB/s", "500 MB/s"
    avgSpeed: int
    totalSize: int


class RestorePointData(TypedDict, total=False):
    """Restore point data from Veeam API."""

    id: str
    name: str
    creationTime: str  # ISO 8601 datetime
    malwareStatus: str  # Clean, Infected, Suspicious, NotScanned
    originalSize: int
    backupSize: int
    dataSize: int


class WarningInfo(TypedDict, total=False):
    """Warning/error info from task sessions."""

    warningTitle: str
    warningMessage: str
    jobName: str
    severity: str  # Warning, Failed


class TaskData(TypedDict, total=False):
    """Task session data for backup objects."""

    name: str
    sessionId: str
    state: str
    endTime: str  # ISO 8601 datetime
    durationSeconds: int  # Calculated from progress.duration
    progress: SessionProgress


class JobSettings(TypedDict, total=False):
    """Monitored settings of a job, from /api/v1/jobs."""

    enabled: bool
    scheduled: bool
    encrypted: bool


class JobData(TypedDict, total=False):
    """Backup job data from /api/v1/jobs/states."""

    name: str
    type: str  # VSphereBackup, HyperVBackup, BackupCopy, etc.
    status: str  # Running, Inactive, Disabled, Enabled
    lastResult: str  # Success, Warning, Failed, None
    lastRun: str  # ISO 8601 datetime
    nextRun: str  # ISO 8601 datetime
    progressPercent: int
    objectsCount: int
    repositoryName: str
    description: str
    workload: str
    lastRunAgeSeconds: int  # Enriched: seconds since lastRun
    backupServer: str  # Enriched: server name
    sessionProgress: SessionProgress
    settings: JobSettings  # Enriched: from /api/v1/jobs


class RepositoryData(TypedDict, total=False):
    """Repository data from /api/v1/backupInfrastructure/repositories/states."""

    name: str
    type: str  # WinLocal, Smb, AzureBlob, AmazonS3, etc.
    capacityGB: int
    freeGB: int
    usedSpaceGB: int
    isOnline: bool
    isOutOfDate: bool
    hostName: str
    path: str
    description: str
    id: str


class ProxyData(TypedDict, total=False):
    """Proxy data from /api/v1/backupInfrastructure/proxies/states."""

    name: str
    state: str
    type: str  # ViProxy, HvProxy, GeneralPurposeProxy
    hostName: str
    isDisabled: bool
    description: str
    id: str


class BackupObjectData(TypedDict, total=False):
    """Backup object data (VM, agent, etc.) with enriched fields."""

    name: str
    type: str  # VirtualMachine, Computer, VCloud
    platformName: str
    jobName: str  # Enriched: from job lookup
    restorePointsCount: int
    lastRunFailed: bool
    jobRunning: bool
    backupServer: str  # Enriched: server name
    backupAgeSeconds: int  # Enriched: seconds since last backup
    taskData: TaskData
    latestRestorePoint: RestorePointData
    warningInfo: WarningInfo


# Section type aliases for check plugins
JobSection = dict[str, JobData]
RepositorySection = dict[str, RepositoryData]
ProxySection = dict[str, ProxyData]
BackupObjectSection = dict[str, BackupObjectData]


# =============================================================================
# SECTION PARSING
# =============================================================================


def parse_json_section(string_table: StringTable) -> list[dict[str, Any]] | dict[str, Any] | None:
    """Parse JSON output from special agent sections.

    This is the generic JSON parser used by all Veeam REST check plugins.
    Handles both list and dict JSON structures.

    Args:
        string_table: Raw string table from agent output.

    Returns:
        Parsed JSON as list or dict, or None if parsing fails.
    """
    if not string_table:
        return None
    try:
        json_str = "".join(line[0] for line in string_table)
        return json.loads(json_str)
    except (json.JSONDecodeError, IndexError):
        return None


_MALWARE_SEVERITY = {"Clean": 0, "Informative": 1, "Suspicious": 2, "Infected": 3}
_ISSUE_SEVERITY = {"Warning": 1, "Failed": 2}


def _restore_point_time(record: Mapping[str, Any]) -> str:
    # ISO 8601 timestamps of one API in UTC compare correctly as strings
    return (record.get("latestRestorePoint") or {}).get("creationTime") or ""


def merge_backup_records(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Merge the records of one machine sent by several Veeam backup servers.

    The record with the newest restore point is the base; the highest restore
    point count, a failed last run, the worst warning and malware findings of
    all records are kept (same rules as the special agent's merge of several
    backup chains).
    """
    if not records:
        return None
    if len(records) == 1:
        return records[0]
    merged = dict(
        max(records, key=lambda r: (_restore_point_time(r), r.get("restorePointsCount") or 0))
    )
    merged["restorePointsCount"] = max(r.get("restorePointsCount") or 0 for r in records)
    merged["lastRunFailed"] = any(r.get("lastRunFailed") for r in records)
    warnings = [r["warningInfo"] for r in records if r.get("warningInfo")]
    if warnings:
        merged["warningInfo"] = max(
            warnings, key=lambda w: _ISSUE_SEVERITY.get(w.get("severity"), 0)
        )
    statuses = [r.get("worstMalwareStatus") for r in records] + [
        (r.get("latestRestorePoint") or {}).get("malwareStatus") for r in records
    ]
    worst = max(
        (
            s
            for s in statuses
            if s and _MALWARE_SEVERITY.get(s, 0) >= _MALWARE_SEVERITY["Suspicious"]
        ),
        key=lambda s: _MALWARE_SEVERITY[s],
        default=None,
    )
    if worst is not None:
        merged["worstMalwareStatus"] = worst
    return merged


def parse_backup_records(string_table: StringTable) -> dict[str, Any] | None:
    """Parse a piggyback backup section: one JSON document per line.

    The same machine can be backed up by several Veeam backup servers. Their
    piggyback data ends up in one section, so each line is parsed on its own
    and the records are merged.
    """
    records = []
    for line in string_table:
        if not line or not line[0].strip():
            continue
        try:
            record = json.loads(line[0])
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return merge_backup_records(records)


# =============================================================================
# RATE & DURATION PARSING
# =============================================================================


def parse_rate_to_bytes_per_second(rate_str: str) -> float | None:
    """Parse rate string like '1,1 GB/s', '500 MB/s', or '131,9 MB' to bytes/second.

    Note: Veeam API may return rate without '/s' suffix (e.g., '131,9 MB').
    """
    if not rate_str:
        return None
    try:
        # Handle European decimal format (1,1 -> 1.1)
        rate_str = rate_str.replace(",", ".")
        parts = rate_str.split()
        if len(parts) != 2:
            return None
        value = float(parts[0])
        unit = parts[1].upper()
        # Support both "MB/S" and "MB" formats (Veeam API inconsistency)
        multipliers = {
            "B/S": 1,
            "KB/S": 1024,
            "MB/S": 1024**2,
            "GB/S": 1024**3,
            "TB/S": 1024**4,
            "B": 1,
            "KB": 1024,
            "MB": 1024**2,
            "GB": 1024**3,
            "TB": 1024**4,
        }
        return value * multipliers.get(unit, 1)
    except (ValueError, IndexError):
        return None


def parse_duration_to_seconds(duration_str: str) -> int | None:
    """Parse duration string like '00:03:26' or '1.00:03:26' to seconds."""
    if not duration_str:
        return None
    try:
        parts = duration_str.split(":")
        if len(parts) == 3:
            # Check if first part contains days (e.g., "1.00")
            hours_part = parts[0]
            if "." in hours_part:
                days_str, hours_str = hours_part.split(".", 1)
                days = int(days_str)
                hours = int(hours_str)
            else:
                days = 0
                hours = int(hours_part)
            minutes = int(parts[1])
            seconds = int(parts[2])
            return days * 86400 + hours * 3600 + minutes * 60 + seconds
    except (ValueError, IndexError):
        pass
    return None


def format_duration_hms(seconds: int) -> str:
    """Format duration as HH:MM:SS."""
    hours, remainder = divmod(int(seconds), 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_datetime(iso_string: str | None) -> str | None:
    """Format ISO 8601 datetime to readable format (DD.MM.YYYY HH:MM:SS).

    Args:
        iso_string: ISO 8601 datetime string (e.g., "2025-01-22T10:30:00Z").

    Returns:
        Formatted datetime string (e.g., "22.01.2025 10:30:00") or original string on error.
    """
    if not iso_string:
        return None
    try:
        from datetime import datetime

        dt = datetime.fromisoformat(iso_string.replace("Z", "+00:00"))
        return dt.strftime("%d.%m.%Y %H:%M:%S")
    except (ValueError, TypeError):
        return iso_string  # Return original if parsing fails


# =============================================================================
# BACKUP CHECK HELPERS
# =============================================================================

# Default malware status to state mapping
MALWARE_STATUS_DEFAULTS: dict[str, str] = {
    "Clean": "ok",
    "Infected": "crit",
    "Suspicious": "warn",
    "NotScanned": "warn",
}


def get_malware_state(malware_status: str, params: Mapping[str, Any]) -> State:
    """Get the Checkmk State for a malware status based on params or defaults.

    Args:
        malware_status: The malware status string from the API.
        params: Check parameters with optional malware_status_states override.

    Returns:
        Checkmk State (OK, WARN, or CRIT).
    """
    state_map = {"ok": State.OK, "warn": State.WARN, "crit": State.CRIT}

    # Get configured overrides
    malware_states = params.get("malware_status_states", {})

    # Start with defaults and apply overrides
    effective_mapping: dict[str, State] = {
        "Clean": State.OK,
        "Infected": State.CRIT,
        "Suspicious": State.WARN,
        "NotScanned": State.WARN,
    }
    for status, state_str in malware_states.items():
        if state_str in state_map:
            effective_mapping[status] = state_map[state_str]

    return effective_mapping.get(malware_status, State.OK)


def yield_backup_metrics(
    data: Mapping[str, Any],
    params: Mapping[str, Any],
    restore_point_count: int,
    include_extra_metrics: bool = False,
) -> CheckResult:
    """Yield common backup check results and metrics.

    This shared function handles the common check logic for both
    veeam_rest_backup_objects and veeam_rest_vm_backup plugins.

    Args:
        data: The backup object/section data dict.
        params: Check parameters from ruleset.
        restore_point_count: Number of restore points.
        include_extra_metrics: If True, include additional metrics (avg_speed, etc.).

    Yields:
        Result and Metric objects for the check.
    """
    # --- Restore Points Metrics and Thresholds ---
    # Lower and upper levels are evaluated in a single check_levels() call so the
    # count is rendered exactly once, no matter how many thresholds are configured.
    # The calling check plugins must not add the count to their summary themselves.
    min_warn = params.get("restore_points_min_warn")
    min_crit = params.get("restore_points_min_crit")
    max_warn = params.get("restore_points_max_warn")
    max_crit = params.get("restore_points_max_crit")

    yield from check_levels(
        restore_point_count,
        levels_lower=(
            ("fixed", (min_warn, min_crit))
            if min_warn is not None and min_crit is not None
            else None
        ),
        levels_upper=(
            ("fixed", (max_warn, max_crit))
            if max_warn is not None and max_crit is not None
            else None
        ),
        metric_name="veeam_rest_backup_restore_points",
        render_func=lambda x: str(int(x)),
        label="Restore points",
    )

    if data.get("jobRunning"):
        yield Result(
            state=State.OK,
            notice="Backup job is running, showing the result of the previous run",
        )

    # --- Warning Info from Task Sessions ---
    warning_info = data.get("warningInfo")
    if warning_info:
        warning_title = warning_info.get("warningTitle", "Unknown")
        warning_msg = warning_info.get("warningMessage", "")
        warning_job = warning_info.get("jobName", "")
        severity = warning_info.get("severity", "Warning")

        issue_state = State.CRIT if severity == "Failed" else State.WARN
        issue_label = "Job error" if severity == "Failed" else "Job warning"

        yield Result(state=issue_state, summary=f"{issue_label}: {warning_title}")
        if warning_msg:
            yield Result(state=State.OK, notice=f"{severity} details: {warning_msg}")
        if warning_job:
            yield Result(state=State.OK, notice=f"{severity} from job: {warning_job}")

    # --- Backup Age ---
    backup_age = data.get("backupAgeSeconds")
    if backup_age is not None:
        age_warn_hours = params.get("backup_age_warn")
        age_crit_hours = params.get("backup_age_crit")

        # Convert hours to seconds for comparison
        levels = None
        if age_warn_hours and age_crit_hours:
            levels = ("fixed", (age_warn_hours * 3600, age_crit_hours * 3600))

        yield from check_levels(
            backup_age,
            levels_upper=levels,
            metric_name="veeam_rest_backup_age",
            render_func=render.timespan,
            label="Backup age",
        )

    # --- Task Data (VM backups only) ---
    task_data = data.get("taskData")
    if task_data:
        progress = task_data.get("progress") or {}

        if task_data.get("source") == "jobSession":
            job_result = (task_data.get("result") or {}).get("result")
            yield Result(
                state=State.OK,
                notice=f"Last job session: {job_result or 'unknown'} "
                "(no task data for this backup type, result taken from the job)",
            )

        # Processed size
        processed_size = progress.get("processedSize")
        if processed_size is not None:
            yield Result(state=State.OK, summary=f"Processed: {render.bytes(processed_size)}")
            yield Metric("veeam_rest_backup_size_processed", processed_size)

        # Duration
        duration = task_data.get("durationSeconds")
        if duration is not None:
            yield Result(state=State.OK, summary=f"Duration: {format_duration_hms(duration)}")
            yield Metric("veeam_rest_backup_duration", duration)

        # Speed/processing rate
        rate = progress.get("processingRate")
        if rate:
            speed = parse_rate_to_bytes_per_second(rate)
            if speed is not None:
                yield Result(state=State.OK, notice=f"Speed: {render.iobandwidth(speed)}")
                yield Metric("veeam_rest_backup_speed", speed)

        # Bottleneck
        bottleneck = progress.get("bottleneck")
        if bottleneck and bottleneck not in ("NotDefined", "Unknown"):
            yield Result(state=State.OK, notice=f"Bottleneck: {bottleneck}")

        # Additional size metrics
        read_size = progress.get("readSize")
        if read_size is not None:
            yield Metric("veeam_rest_backup_size_read", read_size)

        transferred_size = progress.get("transferredSize")
        if transferred_size is not None:
            yield Metric("veeam_rest_backup_size_transferred", transferred_size)

        # Extra metrics (only for backup_objects)
        if include_extra_metrics:
            avg_speed = progress.get("avgSpeed")
            if avg_speed is not None:
                yield Metric("veeam_rest_backup_avg_speed", avg_speed)

            total_size = progress.get("totalSize")
            if total_size is not None:
                yield Metric("veeam_rest_backup_total_size", total_size)

    # --- Latest Restore Point ---
    latest_rp = data.get("latestRestorePoint")
    if latest_rp:
        # Malware status
        malware_status = latest_rp.get("malwareStatus")
        if malware_status:
            status_state = get_malware_state(malware_status, params)
            yield Result(state=status_state, summary=f"Malware scan: {malware_status}")

    # Suspicious/Infected found on an older restore point than the latest one
    worst_malware = data.get("worstMalwareStatus")
    if worst_malware and worst_malware != (latest_rp or {}).get("malwareStatus"):
        yield Result(
            state=get_malware_state(worst_malware, params),
            summary=f"Older restore point malware scan: {worst_malware}",
        )

    if latest_rp:
        # Size from restore point (fallback if no task data)
        if not task_data or not (task_data.get("progress") or {}).get("processedSize"):
            original_size = latest_rp.get("originalSize")
            if original_size is not None:
                yield Result(state=State.OK, summary=f"Size: {render.bytes(original_size)}")
                yield Metric("veeam_rest_backup_size_processed", original_size)

        # Creation time
        creation_time = latest_rp.get("creationTime")
        if creation_time:
            formatted_time = format_datetime(creation_time) or creation_time
            yield Result(state=State.OK, notice=f"Last backup: {formatted_time}")

        # Extra metrics from restore point (only for backup_objects)
        if include_extra_metrics:
            backup_size = latest_rp.get("backupSize")
            if backup_size is not None:
                yield Metric("veeam_rest_backup_backup_size", backup_size)

            data_size = latest_rp.get("dataSize")
            if data_size is not None:
                yield Metric("veeam_rest_backup_data_size", data_size)

    # --- Backup Server Info ---
    backup_server = data.get("backupServer")
    if backup_server:
        yield Result(state=State.OK, notice=f"Backup server: {backup_server}")
