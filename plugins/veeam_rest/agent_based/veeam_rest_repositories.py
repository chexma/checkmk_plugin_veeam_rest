#!/usr/bin/env python3
"""
Check plugin for Veeam Backup Repositories.

Monitors repository capacity, usage, and online status.
"""

from collections.abc import Mapping
from typing import Any

from cmk.agent_based.v2 import (
    AgentSection,
    CheckPlugin,
    CheckResult,
    DiscoveryResult,
    Metric,
    Result,
    Service,
    State,
    check_levels,
    render,
)

from cmk_addons.plugins.veeam_rest.lib import parse_json_section

# =============================================================================
# SECTION PARSING
# =============================================================================

Section = dict[str, dict[str, Any]]  # "Category - Name" -> repository data

GIB = 1024**3


def _get_repo_item(repo: dict[str, Any]) -> str | None:
    """Get the service item name for a repository."""
    name = repo.get("name")
    if not name:
        return None
    category = _get_repo_category(repo)
    return f"{category} - {name}"


def parse_veeam_rest_repositories(string_table) -> Section | None:
    """Parse JSON list of repositories into dict by 'Category - Name' for O(1) lookup."""
    data = parse_json_section(string_table)
    if not data or not isinstance(data, list):
        return None
    result = {}
    for repo in data:
        item = _get_repo_item(repo)
        if item:
            result[item] = repo
    return result or None


agent_section_veeam_rest_repositories = AgentSection(
    name="veeam_rest_repositories",
    parse_function=parse_veeam_rest_repositories,
)


# =============================================================================
# TYPE MAPPING
# =============================================================================

# Map API repository types to human-readable category prefixes
REPO_TYPE_CATEGORY = {
    # Local repositories
    "WinLocal": "Local",
    "LinuxLocal": "Local",
    "LinuxHardened": "Hardened",
    # Network shares
    "Smb": "SMB",
    "Nfs": "NFS",
    # Cloud storage
    "AzureBlob": "Azure",
    "AzureDataBox": "Azure DataBox",
    "AzureArchive": "Azure Archive",
    "AmazonS3": "S3",
    "AmazonSnowballEdge": "Snowball",
    "AmazonS3Glacier": "Glacier",
    "S3Compatible": "S3",
    "S3GlacierCompatible": "S3 Glacier",
    "GoogleCloud": "GCS",
    "IBMCloud": "IBM Cloud",
    "WasabiCloud": "Wasabi",
    "VeeamDataCloudVault": "Veeam Cloud",
    "SmartObjectS3": "S3",
    "S3Integrated": "S3",
    "Cloud": "Cloud",
    # Deduplication appliances
    # (the second name of a type is the one used since API revision 1.3-rev2/rev3)
    "DDBoost": "DataDomain",
    "DellDataDomain": "DataDomain",
    "ExaGrid": "ExaGrid",
    "HPStoreOnceIntegration": "StoreOnce",
    "HPStoreOnce": "StoreOnce",
    "HPEStoreOnce": "StoreOnce",
    "HPEStoreOnceCloudBank": "HPStoreOnceCloudBank",
    "Quantum": "Quantum",
    "QuantumDXi": "Quantum",
    "Infinidat": "Infinidat",
    "Fujitsu": "Fujitsu",
    # Other
    "ExtendableRepository": "Extendable",
}


def _get_repo_category(repo: dict[str, Any]) -> str:
    """Determine the repository category for service naming."""
    # Check if this is a scale-out extent
    if repo.get("scaleOutRepositoryDetails"):
        extent_type = repo["scaleOutRepositoryDetails"].get("extentType", "")
        if extent_type == "Performance":
            return "SOBR Extent"
        elif extent_type == "Capacity":
            return "SOBR Capacity"
        elif extent_type == "Archive":
            return "SOBR Archive"
        return "SOBR Extent"

    # Get type from mapping or use raw type
    repo_type: str = repo.get("type", "Unknown")
    return REPO_TYPE_CATEGORY.get(repo_type, repo_type)


# =============================================================================
# DISCOVERY
# =============================================================================


def discover_veeam_rest_repositories(section: Section) -> DiscoveryResult:
    """Discover backup repositories."""
    if not section:
        return

    for item in section:
        yield Service(item=item)


# =============================================================================
# CHECK FUNCTION
# =============================================================================


def _check_space(
    capacity_gb: float,
    free_gb: float,
    used_space_gb: float,
    params: Mapping[str, Any],
) -> CheckResult:
    """Check used and free space of a repository or a scale-out repository tier."""
    if capacity_gb <= 0:
        # Object storage without a limit reports -1 as capacity and free space
        used_bytes = used_space_gb * GIB
        yield Result(
            state=State.OK,
            summary=f"Used: {render.disksize(used_bytes)}, no capacity reported",
        )
        yield Metric("veeam_rest_repository_used", used_bytes)
        return

    # Note: usedSpaceGB from API can be incorrect (shows logical data size, not actual disk usage)
    # Calculate actual used space from capacity - free for accurate percentage
    used_gb = capacity_gb - free_gb
    used_percent = (used_gb / capacity_gb) * 100
    capacity_bytes = capacity_gb * GIB
    free_bytes = free_gb * GIB
    used_bytes = used_gb * GIB

    # Check usage levels
    usage_levels = params.get("usage_levels")
    if usage_levels:
        # Handle both formats: ("fixed", (w, c)) and bare (w, c)
        if isinstance(usage_levels, tuple) and len(usage_levels) == 2:
            if isinstance(usage_levels[0], str):
                # Already in ("fixed", (w, c)) format
                levels = usage_levels
            else:
                # Bare (w, c) format - wrap it
                levels = ("fixed", usage_levels)
        else:
            levels = usage_levels
        yield from check_levels(
            used_percent,
            levels_upper=levels,
            metric_name="veeam_rest_repository_used_percent",
            label="Used",
            render_func=render.percent,
            boundaries=(0, 100),
        )
    else:
        yield Result(
            state=State.OK,
            summary=f"Used: {render.percent(used_percent)}",
        )
        yield Metric("veeam_rest_repository_used_percent", used_percent, boundaries=(0, 100))

    # Check free space levels (lower threshold - alert when free space is LOW)
    free_space_levels = params.get("free_space_levels")
    if free_space_levels:
        # Handle both formats: ("fixed", (w, c)) and bare (w, c)
        if isinstance(free_space_levels, tuple) and len(free_space_levels) == 2:
            if isinstance(free_space_levels[0], str):
                # ("fixed", (warn_bytes, crit_bytes)) format
                levels = free_space_levels
            else:
                # Legacy bare (warn_gb, crit_gb) format - convert to bytes
                warn_bytes_threshold = free_space_levels[0] * 1024 * 1024 * 1024
                crit_bytes_threshold = free_space_levels[1] * 1024 * 1024 * 1024
                levels = ("fixed", (warn_bytes_threshold, crit_bytes_threshold))
        else:
            levels = free_space_levels

        yield from check_levels(
            free_bytes,
            levels_lower=levels,
            metric_name="veeam_rest_repository_free",
            label="Free",
            render_func=render.disksize,
        )

    # Capacity info
    yield Result(
        state=State.OK,
        summary=f"Capacity: {render.disksize(capacity_bytes)}, Free: {render.disksize(free_bytes)}",
    )

    # Metrics (repository_free may already be yielded by check_levels above)
    yield Metric("veeam_rest_repository_capacity", capacity_bytes)
    if not free_space_levels:
        yield Metric("veeam_rest_repository_free", free_bytes)
    yield Metric("veeam_rest_repository_used", used_bytes)


def check_veeam_rest_repositories(
    item: str,
    params: Mapping[str, Any],
    section: Section,
) -> CheckResult:
    """Check a single backup repository."""
    if not section:
        yield Result(state=State.UNKNOWN, summary="No data received from agent")
        return

    # O(1) lookup by "Category - Name"
    repo = section.get(item)
    if repo is None:
        yield Result(state=State.UNKNOWN, summary="Repository not found")
        return

    # Extract repository properties
    repo_type = repo.get("type", "Unknown")
    capacity_gb = repo.get("capacityGB", 0)
    free_gb = repo.get("freeGB", 0)
    is_online = repo.get("isOnline", True)
    is_outdated = repo.get("isOutOfDate", False)
    host_name = repo.get("hostName", "")
    path = repo.get("path", "")

    # Check online status
    if not is_online:
        yield Result(state=State.CRIT, summary="Repository is OFFLINE")
        return

    # Check outdated components
    if is_outdated:
        yield Result(state=State.WARN, summary="Repository has outdated components")

    yield from _check_space(capacity_gb, free_gb, repo.get("usedSpaceGB") or 0, params)

    # Additional properties for details
    description = repo.get("description", "")
    repo_id = repo.get("id", "")
    scaleout_details = repo.get("scaleOutRepositoryDetails", {})

    # Details section
    yield Result(state=State.OK, notice=f"Type: {repo_type}")

    if host_name:
        yield Result(state=State.OK, notice=f"Host: {host_name}")

    if path:
        yield Result(state=State.OK, notice=f"Path: {path}")

    if description:
        yield Result(state=State.OK, notice=f"Description: {description}")

    # Scale-out repository details
    if scaleout_details:
        extent_type = scaleout_details.get("extentType", "")
        membership = scaleout_details.get("membership", "")
        if extent_type:
            yield Result(state=State.OK, notice=f"Extent Type: {extent_type}")
        if membership:
            yield Result(state=State.OK, notice=f"Member of: {membership}")

    if repo_id:
        yield Result(state=State.OK, notice=f"ID: {repo_id}")


check_plugin_veeam_rest_repositories = CheckPlugin(
    name="veeam_rest_repositories",
    service_name="Veeam Repository %s",
    discovery_function=discover_veeam_rest_repositories,
    check_function=check_veeam_rest_repositories,
    check_default_parameters={
        "usage_levels": ("fixed", (80.0, 90.0)),  # Warn at 80%, Crit at 90%
    },
    check_ruleset_name="veeam_rest_repositories",
)


# =============================================================================
# SCALE-OUT REPOSITORY TIERS
# =============================================================================


def _get_tier_item(repo: Mapping[str, Any]) -> str | None:
    """Service item of the tier a repository belongs to, None if it is no extent."""
    details = repo.get("scaleOutRepositoryDetails") or {}
    if not details.get("membership") or not details.get("extentType"):
        return None
    return f"{details['membership']} {details['extentType']}"


def discover_veeam_rest_sobr_tiers(section: Section) -> DiscoveryResult:
    """Discover the tiers of all scale-out repositories."""
    items = (_get_tier_item(repo) for repo in section.values())
    for item in dict.fromkeys(item for item in items if item):
        yield Service(item=item)


def check_veeam_rest_sobr_tiers(
    item: str,
    params: Mapping[str, Any],
    section: Section,
) -> CheckResult:
    """Check the space of all extents of a tier together.

    Extents that are offline are reported, but not counted: their space can't be used.
    """
    extents = [repo for repo in section.values() if _get_tier_item(repo) == item]
    if not extents:
        return

    online = [extent for extent in extents if extent.get("isOnline", True)]
    offline = [extent["name"] for extent in extents if not extent.get("isOnline", True)]

    if online:
        capacities = [extent.get("capacityGB") or 0 for extent in online]
        # A sum is only meaningful if all extents report their capacity
        limited = all(capacity > 0 for capacity in capacities)
        yield from _check_space(
            sum(capacities) if limited else 0,
            sum(extent.get("freeGB") or 0 for extent in online),
            sum(extent.get("usedSpaceGB") or 0 for extent in online),
            params,
        )

    if offline:
        yield Result(
            state=State.WARN if online else State.CRIT,
            summary=f"Extents: {len(extents)}, offline: {', '.join(offline)}",
        )
    else:
        yield Result(state=State.OK, summary=f"Extents: {len(extents)}")

    for extent in online:
        capacity = extent.get("capacityGB") or 0
        free = extent.get("freeGB") or 0
        if capacity > 0:
            space = (
                f"Used: {render.percent((capacity - free) / capacity * 100)}, "
                f"Free: {render.disksize(free * GIB)}"
            )
        else:
            space = f"Used: {render.disksize((extent.get('usedSpaceGB') or 0) * GIB)}"
        yield Result(state=State.OK, notice=f"{extent['name']}: {space}")


check_plugin_veeam_rest_sobr_tiers = CheckPlugin(
    name="veeam_rest_sobr_tiers",
    service_name="Veeam SOBR Tier %s",
    sections=["veeam_rest_repositories"],
    discovery_function=discover_veeam_rest_sobr_tiers,
    check_function=check_veeam_rest_sobr_tiers,
    check_default_parameters={
        "usage_levels": ("fixed", (80.0, 90.0)),
    },
    check_ruleset_name="veeam_rest_repositories",
)
