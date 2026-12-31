#!/usr/bin/env python3
"""
WATO ruleset for the Veeam REST API special agent.

This defines the configuration form in Setup > Agents > Other integrations.
"""

from cmk.rulesets.v1 import Help, Label, Title
from cmk.rulesets.v1.form_specs import (
    BooleanChoice,
    DefaultValue,
    DictElement,
    Dictionary,
    Integer,
    MultipleChoice,
    MultipleChoiceElement,
    Password,
    SingleChoice,
    SingleChoiceElement,
    String,
    TimeMagnitude,
    TimeSpan,
    migrate_to_password,
    validators,
)
from cmk.rulesets.v1.rule_specs import SpecialAgent, Topic


def _parameter_form() -> Dictionary:
    return Dictionary(
        title=Title("Veeam Backup & Replication (REST API)"),
        help_text=Help(
            "This rule configures the special agent for monitoring "
            "Veeam Backup & Replication servers via REST API. "
            "Requires Veeam B&R 13.0.1 or later with REST API enabled on port 9419."
        ),
        elements={
            # Connection settings
            "port": DictElement(
                required=False,
                parameter_form=Integer(
                    title=Title("REST API Port"),
                    help_text=Help("Default is 9419"),
                    prefill=DefaultValue(9419),
                    custom_validate=(validators.NumberInRange(min_value=1, max_value=65535),),
                ),
            ),
            "username": DictElement(
                required=True,
                parameter_form=String(
                    title=Title("Username"),
                    help_text=Help("Veeam admin username. Format: DOMAIN\\user or user@domain.com"),
                ),
            ),
            "password": DictElement(
                required=True,
                parameter_form=Password(
                    title=Title("Password"),
                    help_text=Help("Password for the Veeam admin user"),
                    migrate=migrate_to_password,
                ),
            ),
            "no_cert_check": DictElement(
                required=False,
                parameter_form=BooleanChoice(
                    title=Title("Disable SSL Certificate Verification"),
                    label=Label("Do not verify SSL certificate"),
                    help_text=Help(
                        "Use this for self-signed certificates. "
                        "Not recommended for production environments."
                    ),
                    prefill=DefaultValue(False),
                ),
            ),
            "timeout": DictElement(
                required=False,
                parameter_form=Integer(
                    title=Title("Connection Timeout"),
                    help_text=Help("Timeout in seconds for API requests"),
                    prefill=DefaultValue(60),
                    custom_validate=(validators.NumberInRange(min_value=5, max_value=300),),
                ),
            ),
            "api_version": DictElement(
                required=False,
                parameter_form=SingleChoice(
                    title=Title("REST API Version"),
                    help_text=Help(
                        "By default, the newest version accepted by the Veeam server is used. "
                        "Select a version only if this does not work: with a version older than "
                        "the server, services such as the backup jobs can disappear."
                    ),
                    elements=[
                        SingleChoiceElement(name="auto", title=Title("Automatic")),
                        SingleChoiceElement(name="rev1", title=Title("1.3-rev1 (Veeam 13.0.1)")),
                        SingleChoiceElement(name="rev2", title=Title("1.3-rev2 (Veeam 13.1)")),
                        SingleChoiceElement(name="rev3", title=Title("1.3-rev3 (Veeam 13.2)")),
                    ],
                    prefill=DefaultValue("auto"),
                ),
            ),
            # Data collection options
            "sections": DictElement(
                required=False,
                parameter_form=MultipleChoice(
                    title=Title("Sections to Collect"),
                    help_text=Help(
                        "Select which data sections to retrieve from Veeam. "
                        "More sections mean more API calls and longer check times."
                    ),
                    elements=[
                        MultipleChoiceElement(
                            name="jobs",
                            title=Title("Backup Jobs"),
                        ),
                        MultipleChoiceElement(
                            name="repositories",
                            title=Title("Repositories"),
                        ),
                        MultipleChoiceElement(
                            name="proxies",
                            title=Title("Proxies"),
                        ),
                        MultipleChoiceElement(
                            name="managed_servers",
                            title=Title("Managed Servers"),
                        ),
                        MultipleChoiceElement(
                            name="license",
                            title=Title("License Information"),
                        ),
                        MultipleChoiceElement(
                            name="server",
                            title=Title("Backup Server Information"),
                        ),
                        MultipleChoiceElement(
                            name="scaleout_repositories",
                            title=Title("Scale-Out Repositories"),
                        ),
                        MultipleChoiceElement(
                            name="wan_accelerators",
                            title=Title("WAN Accelerators"),
                        ),
                        MultipleChoiceElement(
                            name="replicas",
                            title=Title("Replicas"),
                        ),
                        MultipleChoiceElement(
                            name="config_backup",
                            title=Title("Configuration Backup"),
                        ),
                        MultipleChoiceElement(
                            name="security",
                            title=Title("Security Compliance"),
                        ),
                    ],
                    prefill=DefaultValue(
                        [
                            "jobs",
                            "repositories",
                            "proxies",
                            "managed_servers",
                            "license",
                            "server",
                            "scaleout_repositories",
                            "wan_accelerators",
                            "replicas",
                            "config_backup",
                            "security",
                        ]
                    ),
                ),
            ),
            # Service output options
            "backup_mode": DictElement(
                required=False,
                parameter_form=SingleChoice(
                    title=Title("Backup Services"),
                    help_text=Help(
                        "Configure how backup object services are created. "
                        "Piggyback attaches services to target VMs/hosts, Server creates services "
                        "directly on the Veeam server."
                    ),
                    elements=[
                        SingleChoiceElement(name="disabled", title=Title("Disabled")),
                        SingleChoiceElement(
                            name="piggyback_vms",
                            title=Title("Attach to Hosts"),
                        ),
                        SingleChoiceElement(
                            name="backup_server",
                            title=Title("Attach to Backup Server"),
                        ),
                    ],
                    prefill=DefaultValue("disabled"),
                ),
            ),
            # Filtering options
            "session_age": DictElement(
                required=False,
                parameter_form=TimeSpan(
                    title=Title("Fetch Data From Last"),
                    help_text=Help(
                        "Fetches task sessions and restore points from the specified time range. "
                        "This affects backup metrics (size, duration) and malware scan status. "
                        "Recommended: 24h for daily backups, 7 days for weekly, "
                        "14 days for bi-weekly. "
                        "Shorter values improve API performance significantly."
                    ),
                    displayed_magnitudes=[TimeMagnitude.HOUR, TimeMagnitude.DAY],
                    prefill=DefaultValue(86400),  # 24 hours
                ),
            ),
            # Caching options
            "no_cache": DictElement(
                required=False,
                parameter_form=BooleanChoice(
                    title=Title("Disable Caching"),
                    label=Label("Disable all section caching"),
                    help_text=Help(
                        "By default, sections are cached to reduce API load. "
                        "Enable this to always fetch fresh data."
                    ),
                    prefill=DefaultValue(False),
                ),
            ),
            "cache_intervals": DictElement(
                required=False,
                parameter_form=Dictionary(
                    title=Title("Cache Intervals per Section"),
                    help_text=Help(
                        "Override default cache intervals for specific sections. "
                        "Set to 0 to disable caching for a section. "
                        "Leave empty to use defaults."
                    ),
                    elements={
                        "jobs": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("Backup Jobs"),
                                help_text=Help("Default: 5 minutes"),
                                displayed_magnitudes=[TimeMagnitude.MINUTE, TimeMagnitude.HOUR],
                                prefill=DefaultValue(300),
                            ),
                        ),
                        "repositories": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("Repositories"),
                                help_text=Help("Default: 30 minutes"),
                                displayed_magnitudes=[TimeMagnitude.MINUTE, TimeMagnitude.HOUR],
                                prefill=DefaultValue(1800),
                            ),
                        ),
                        "proxies": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("Proxies"),
                                help_text=Help("Default: 1 hour"),
                                displayed_magnitudes=[TimeMagnitude.MINUTE, TimeMagnitude.HOUR],
                                prefill=DefaultValue(3600),
                            ),
                        ),
                        "managed_servers": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("Managed Servers"),
                                help_text=Help("Default: 1 hour"),
                                displayed_magnitudes=[TimeMagnitude.MINUTE, TimeMagnitude.HOUR],
                                prefill=DefaultValue(3600),
                            ),
                        ),
                        "license": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("License Information"),
                                help_text=Help("Default: 24 hours"),
                                displayed_magnitudes=[TimeMagnitude.HOUR, TimeMagnitude.DAY],
                                prefill=DefaultValue(86400),
                            ),
                        ),
                        "server": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("Backup Server Information"),
                                help_text=Help("Default: 24 hours"),
                                displayed_magnitudes=[TimeMagnitude.HOUR, TimeMagnitude.DAY],
                                prefill=DefaultValue(86400),
                            ),
                        ),
                        "scaleout_repositories": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("Scale-Out Repositories"),
                                help_text=Help("Default: 30 minutes"),
                                displayed_magnitudes=[TimeMagnitude.MINUTE, TimeMagnitude.HOUR],
                                prefill=DefaultValue(1800),
                            ),
                        ),
                        "wan_accelerators": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("WAN Accelerators"),
                                help_text=Help("Default: 1 hour"),
                                displayed_magnitudes=[TimeMagnitude.MINUTE, TimeMagnitude.HOUR],
                                prefill=DefaultValue(3600),
                            ),
                        ),
                        "replicas": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("Replicas"),
                                help_text=Help("Default: 5 minutes"),
                                displayed_magnitudes=[TimeMagnitude.MINUTE, TimeMagnitude.HOUR],
                                prefill=DefaultValue(300),
                            ),
                        ),
                        "config_backup": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("Configuration Backup"),
                                help_text=Help("Default: 1 hour"),
                                displayed_magnitudes=[TimeMagnitude.MINUTE, TimeMagnitude.HOUR],
                                prefill=DefaultValue(3600),
                            ),
                        ),
                        "security": DictElement(
                            required=False,
                            parameter_form=TimeSpan(
                                title=Title("Security Compliance"),
                                help_text=Help("Default: 1 hour"),
                                displayed_magnitudes=[TimeMagnitude.MINUTE, TimeMagnitude.HOUR],
                                prefill=DefaultValue(3600),
                            ),
                        ),
                    },
                ),
            ),
        },
    )


rule_spec_veeam_rest = SpecialAgent(
    name="veeam_rest",
    title=Title("Veeam Backup & Replication (REST API)"),
    topic=Topic.APPLICATIONS,
    parameter_form=_parameter_form,
    help_text=Help(
        "Monitors Veeam Backup & Replication servers using the REST API. "
        "Collects backup job status, repository capacity, proxy status, and more."
    ),
)
