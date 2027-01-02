"""Local Streamlit workspace for Verilog compilation and verification."""

from __future__ import annotations

from html import escape
from pathlib import Path
from shutil import which

import streamlit as st

from verilog_debugger.ui.controller import (
    AIControllerError,
    UploadValidationError,
    compile_uploaded_sources,
    execute_test_proposals,
    explain_diagnostics,
    generate_testbench_proposal,
    reverify_candidate_design,
    uploaded_files_to_sources,
    validate_upload_groups,
    verify_uploaded_sources,
)
from verilog_debugger.ui.rendering import (
    render_ai_analysis,
    render_case_overview,
    render_compilation_result,
    render_diagnostic_report,
    render_simulation_result,
    render_source_summary,
    render_test_proposal,
    render_upload_errors,
    render_verification_run,
    render_waveforms,
)
from verilog_debugger.ui.theme import APP_CSS
from verilog_debugger.verification.models import (
    CaseOrigin,
    CaseOutcome,
    CaseResult,
    ComparisonKind,
    ExpectationOrigin,
    SourceFile,
    VerificationCase,
)


def _comparison_summary_counts(comparisons):
    """Summarize comparison records without treating unavailable outcomes as passes."""
    failed_outcomes = {
        CaseOutcome.COMPILE_FAILED,
        CaseOutcome.SIMULATION_FAILED,
        CaseOutcome.EXPECTATIONS_FAILED,
    }
    counts = {
        "unchanged_passing": 0,
        "unchanged_failing": 0,
        "improvement": 0,
        "regression": 0,
        "not_evaluable": 0,
    }
    for comparison in comparisons:
        baseline = comparison.baseline
        candidate = comparison.candidate
        if baseline is None or candidate is None:
            counts["not_evaluable"] += 1
            continue
        baseline_outcome = getattr(baseline, "outcome", None)
        candidate_outcome = getattr(candidate, "outcome", None)
        if baseline_outcome is None or candidate_outcome is None:
            counts["not_evaluable"] += 1
        elif comparison.kind is ComparisonKind.NOT_EVALUABLE:
            counts["not_evaluable"] += 1
        elif comparison.kind is ComparisonKind.UNCHANGED:
            if (
                baseline_outcome is CaseOutcome.EXPECTATIONS_SATISFIED
                and candidate_outcome is CaseOutcome.EXPECTATIONS_SATISFIED
            ):
                counts["unchanged_passing"] += 1
            elif baseline_outcome is candidate_outcome and baseline_outcome in failed_outcomes:
                counts["unchanged_failing"] += 1
            else:
                counts["not_evaluable"] += 1
        elif (
            comparison.kind is ComparisonKind.IMPROVEMENT
            and baseline_outcome in failed_outcomes
            and candidate_outcome is CaseOutcome.EXPECTATIONS_SATISFIED
        ):
            counts["improvement"] += 1
        elif (
            comparison.kind is ComparisonKind.REGRESSION
            and baseline_outcome is CaseOutcome.EXPECTATIONS_SATISFIED
            and candidate_outcome in failed_outcomes
        ):
            counts["regression"] += 1
        else:
            counts["not_evaluable"] += 1
    return counts
from verilog_debugger.verification.validation import validate_case


_NAV_ITEMS = (
    ("⌂  Workspace", "Workspace"),
    ("◷  Run Results", "Run Results"),
    ("≡  Diagnostics", "Diagnostics"),
    ("✓  Verification", "Verification"),
    ("✧  AI Assistant", "AI Assistant"),
)
_LOGO_PATH = Path(__file__).parent / "assets" / "LogicLens-sidebar.png"
_FAVICON_PATH = Path(__file__).parent / "assets" / "logicLensfavicon-trimmed.png"


def _read_upload_group(
    label: str,
    *,
    key: str,
    help_text: str,
    preserve_on_navigation: bool = False,
) -> tuple[SourceFile, ...]:
    """Render an upload group, optionally retaining canonical files across navigation."""
    generation_key = f"{key}_uploader_generation"
    st.session_state.setdefault(generation_key, 0)
    uploader_key = f"{key}_uploader_{st.session_state[generation_key]}"
    if preserve_on_navigation:
        st.file_uploader(
            label,
            type=["v", "sv", "vh", "svh"],
            accept_multiple_files=True,
            key=uploader_key,
            help=help_text,
            on_change=_store_upload_group,
            args=(key, uploader_key),
        )
        st.session_state.setdefault(key, ())
        st.session_state.setdefault(f"{key}_errors", ())
    else:
        uploaded = st.file_uploader(
            label,
            type=["v", "sv", "vh", "svh"],
            accept_multiple_files=True,
            key=uploader_key,
            help=help_text,
        )
        try:
            sources = uploaded_files_to_sources(uploaded)
        except UploadValidationError as exc:
            st.session_state[key] = ()
            st.session_state[f"{key}_errors"] = exc.errors
        else:
            st.session_state[key] = sources
            st.session_state[f"{key}_errors"] = ()
    return st.session_state[key]


def _store_upload_group(
    source_key: str,
    uploader_key: str,
    error_key: str | None = None,
) -> None:
    """Update canonical upload state only after an actual uploader change."""
    resolved_error_key = error_key or f"{source_key}_errors"
    try:
        sources = uploaded_files_to_sources(st.session_state.get(uploader_key))
    except UploadValidationError as exc:
        st.session_state[source_key] = ()
        st.session_state[resolved_error_key] = exc.errors
    else:
        st.session_state[source_key] = sources
        st.session_state[resolved_error_key] = ()


def _clear_upload_group(
    source_key: str,
    error_key: str | None = None,
) -> None:
    """Clear canonical files and make Streamlit render a fresh uploader next run."""
    st.session_state[source_key] = ()
    st.session_state[error_key or f"{source_key}_errors"] = ()
    generation_key = f"{source_key}_uploader_generation"
    st.session_state[generation_key] = st.session_state.get(generation_key, 0) + 1


def _read_candidate_upload_group() -> tuple[SourceFile, ...]:
    """Render candidate uploads without clearing files when Workspace is revisited."""
    generation_key = "candidate_design_sources_uploader_generation"
    st.session_state.setdefault(generation_key, 0)
    uploader_key = f"ui_candidate_design_uploader_{st.session_state[generation_key]}"
    st.file_uploader(
        "Choose candidate design files",
        type=["v", "sv", "vh", "svh"],
        accept_multiple_files=True,
        key=uploader_key,
        help="Choose one or more Verilog/SystemVerilog files for a future candidate comparison.",
        on_change=_store_upload_group,
        args=("candidate_design_sources", uploader_key, "candidate_design_source_errors"),
    )
    st.session_state.setdefault("candidate_design_sources", ())
    st.session_state.setdefault("candidate_design_source_errors", ())
    return st.session_state["candidate_design_sources"]


def _update_progress(status, stage: str) -> None:
    labels = {
        "compilation_started": "Compiling with Icarus Verilog...",
        "compilation_finished": "Compilation stage finished.",
        "simulation_started": "Running the VVP simulation...",
        "simulation_finished": "Simulation stage finished.",
    }
    status.update(label=labels.get(stage, stage), state="running", expanded=True)


def _verification_snapshot(design_sources, testbench_sources, top_module, timeout, lines, markers):
    return (design_sources, testbench_sources, top_module, timeout, lines, markers)


def _current_compilation_snapshot():
    """Return the same input tuple recorded after a compile-only action."""
    return (
        st.session_state.get("design_sources", ()),
        st.session_state.get("design_top_module", ""),
        st.session_state.get("compile_timeout", 30.0),
    )


def _current_verification_snapshot():
    """Return the same input tuple recorded after a verification action."""
    expectations_enabled = st.session_state.get("verification_use_expectations", False)
    expected_lines = (
        tuple(line for line in st.session_state.get("verification_expected_lines", "").splitlines() if line)
        if expectations_enabled else ()
    )
    expected_markers = (
        tuple(marker.strip() for marker in st.session_state.get("verification_expected_markers", "").split(",") if marker.strip())
        if expectations_enabled else ()
    )
    return _verification_snapshot(
        st.session_state.get("design_sources", ()),
        st.session_state.get("testbench_sources", ()),
        st.session_state.get("testbench_top_module", ""),
        st.session_state.get("verification_timeout", 30.0),
        expected_lines,
        expected_markers,
    )


def _candidate_reverification_case_fingerprint(case):
    """Return immutable case inputs relevant to a candidate re-verification."""
    expected = case.expected
    return (
        case.case_id,
        case.name,
        tuple((source.filename, source.content) for source in case.testbench_sources),
        case.top_module,
        case.origin.value,
        None if expected is None else (
            expected.origin.value,
            tuple(expected.lines),
            tuple(expected.markers),
        ),
        case.timeout_seconds,
    )


def _candidate_reverification_eligible_cases():
    """Return current proposals and the latest current, valid uploaded case.

    Entries are ``(source_kind, case, identity)`` triples. Every case is checked
    before it can enter this collection, and all entries with duplicate IDs are
    removed so a later selection cannot be ambiguous.
    """
    def is_valid_case(case):
        try:
            return (
                isinstance(case.case_id, str)
                and bool(case.case_id.strip())
                and not validate_case(case)
                and not validate_upload_groups(design_sources, case.testbench_sources)
                and not validate_upload_groups(candidate_sources, case.testbench_sources)
            )
        except Exception:
            return False

    design_sources = tuple(st.session_state.get("design_sources", ()))
    candidate_sources = tuple(st.session_state.get("candidate_design_sources", ()))
    current_generation_snapshot = (
        design_sources,
        st.session_state.get("ui_ai_test_context", ""),
    )
    entries = []
    proposals = tuple(st.session_state.get("ui_ai_test_proposals", ()))
    proposal_snapshots = tuple(st.session_state.get("ui_ai_test_proposal_snapshots", ()))
    for proposal_index, (proposal, proposal_snapshot) in enumerate(
        zip(proposals, proposal_snapshots)
    ):
        case = getattr(proposal, "case", None)
        if (
            proposal_snapshot == current_generation_snapshot
            and isinstance(case, VerificationCase)
            and isinstance(case.origin, CaseOrigin)
            and (
                case.expected is None
                or isinstance(case.expected.origin, ExpectationOrigin)
            )
            and is_valid_case(case)
        ):
            entries.append(("ai_proposal", case, proposal_index))

    uploaded_result = st.session_state.get("ui_case_result")
    saved_verification_snapshot = st.session_state.get("ui_verification_snapshot")
    current_verification_snapshot = _current_verification_snapshot()
    if (
        isinstance(uploaded_result, CaseResult)
        and uploaded_result.outcome is not CaseOutcome.INVALID_CASE
        and saved_verification_snapshot is not None
        and saved_verification_snapshot == current_verification_snapshot
        and isinstance(uploaded_result.case.origin, CaseOrigin)
        and (
            uploaded_result.case.expected is None
            or isinstance(uploaded_result.case.expected.origin, ExpectationOrigin)
        )
        and is_valid_case(uploaded_result.case)
    ):
        entries.append(("uploaded_testbench", uploaded_result.case, None))

    counts = {}
    for _, case, _ in entries:
        counts[case.case_id] = counts.get(case.case_id, 0) + 1
    duplicate_ids = tuple(sorted(case_id for case_id, count in counts.items() if count > 1))
    st.session_state["ui_candidate_reverify_duplicate_case_ids"] = duplicate_ids
    return tuple(entry for entry in entries if entry[1].case_id not in duplicate_ids)


def _candidate_reverification_snapshot():
    """Build a content-based snapshot of current re-verification decisions."""
    eligible = _candidate_reverification_eligible_cases()
    eligible_by_id = {case.case_id: (kind, case, identity) for kind, case, identity in eligible}
    selected_ids = tuple(st.session_state.get("ui_candidate_reverify_selected_case_ids", ()))
    selected = tuple(
        (
            case_id,
            eligible_by_id[case_id][0],
            eligible_by_id[case_id][2],
            _candidate_reverification_case_fingerprint(eligible_by_id[case_id][1]),
        )
        for case_id in selected_ids
        if case_id in eligible_by_id
    )
    decisions = st.session_state.get("ui_candidate_reverify_expectation_approval_decisions", {})
    if not isinstance(decisions, dict):
        decisions = {}

    def is_explicitly_approved(case_id, case, identity):
        decision = decisions.get(case_id)
        return (
            isinstance(decision, dict)
            and decision.get("proposal_index") == identity
            and decision.get("case_fingerprint")
            == _candidate_reverification_case_fingerprint(case)
            and decision.get("approved") is True
        )

    selected_decisions = tuple(
        (
            case_id,
            is_explicitly_approved(
                case_id, eligible_by_id[case_id][1], eligible_by_id[case_id][2]
            ),
        )
        for case_id, _, _, _ in selected
        if eligible_by_id[case_id][1].expected is not None
        and eligible_by_id[case_id][1].expected.origin is ExpectationOrigin.AI_PROPOSED
    )
    uploaded_result = st.session_state.get("ui_case_result")
    return (
        tuple((source.filename, source.content) for source in st.session_state.get("design_sources", ())),
        tuple((source.filename, source.content) for source in st.session_state.get("candidate_design_sources", ())),
        selected_ids,
        selected,
        selected_decisions,
        st.session_state.get("ui_verification_snapshot"),
        _current_verification_snapshot(),
        id(uploaded_result) if isinstance(uploaded_result, CaseResult) else None,
    )


def _candidate_reverification_stale_categories(previous, current) -> tuple[str, ...]:
    """Name the input groups that differ between saved and current report snapshots."""
    labels = (
        (0, "Baseline design sources"),
        (1, "Candidate design sources"),
    )
    changed = [label for index, label in labels if previous[index] != current[index]]
    if previous[2:4] != current[2:4]:
        changed.append("Selected verification cases")
    if previous[4] != current[4]:
        changed.append("AI expectation approval decisions")

    def testbench_inputs(verification_snapshot):
        if not isinstance(verification_snapshot, tuple) or len(verification_snapshot) != 6:
            return verification_snapshot
        # The first field is the baseline design and is reported separately.
        return verification_snapshot[1:]

    uploaded_result_exists = previous[7] is not None or current[7] is not None
    uploaded_inputs_changed = (
        testbench_inputs(previous[5]) != testbench_inputs(current[5])
        or testbench_inputs(previous[6]) != testbench_inputs(current[6])
    )
    uploaded_freshness_changed = (
        previous[5] is not None
        and current[5] is not None
        and (
            testbench_inputs(previous[5]) == testbench_inputs(previous[6])
        )
        != (
            testbench_inputs(current[5]) == testbench_inputs(current[6])
        )
    )
    if uploaded_result_exists and (
        uploaded_inputs_changed
        or uploaded_freshness_changed
        or previous[7] != current[7]
    ):
        changed.append("Uploaded testbench inputs or freshness")
    return tuple(changed)


def _sync_candidate_reverification_state():
    """Initialize isolated state and discard reports/errors for old inputs."""
    st.session_state.setdefault("ui_candidate_reverify_selected_case_ids", ())
    st.session_state.setdefault("ui_candidate_reverify_selection_snapshot", None)
    st.session_state.setdefault("ui_candidate_reverify_expectation_approval_decisions", {})
    st.session_state.setdefault("ui_candidate_reverify_report", None)
    st.session_state.setdefault("ui_candidate_reverify_report_snapshot", None)
    st.session_state.setdefault("ui_candidate_reverify_stale_notice", ())
    st.session_state.setdefault("ui_candidate_reverify_error", None)

    eligible = _candidate_reverification_eligible_cases()
    decisions = st.session_state["ui_candidate_reverify_expectation_approval_decisions"]
    if not isinstance(decisions, dict):
        decisions = {}
    else:
        decisions = dict(decisions)
    for source_kind, case, identity in eligible:
        if (
            source_kind == "ai_proposal"
            and isinstance(case, VerificationCase)
            and isinstance(case.case_id, str)
            and case.expected is not None
            and case.expected.origin is ExpectationOrigin.AI_PROPOSED
        ):
            fingerprint = _candidate_reverification_case_fingerprint(case)
            current_decision = decisions.get(case.case_id)
            if (
                not isinstance(current_decision, dict)
                or current_decision.get("proposal_index") != identity
                or current_decision.get("case_fingerprint") != fingerprint
            ):
                decisions[case.case_id] = {
                    "proposal_index": identity,
                    "case_fingerprint": fingerprint,
                    "approved": False,
                }
    st.session_state["ui_candidate_reverify_expectation_approval_decisions"] = decisions

    eligible = _candidate_reverification_eligible_cases()
    eligible_ids = tuple(case.case_id for _, case, _ in eligible)
    selected_ids = tuple(
        case_id
        for case_id in st.session_state["ui_candidate_reverify_selected_case_ids"]
        if case_id in eligible_ids
    )
    st.session_state["ui_candidate_reverify_selected_case_ids"] = selected_ids
    snapshot = _candidate_reverification_snapshot()
    selection_snapshot = st.session_state.get("ui_candidate_reverify_selection_snapshot")
    if selection_snapshot is None:
        if selected_ids:
            st.session_state["ui_candidate_reverify_selection_snapshot"] = snapshot
    elif selection_snapshot != snapshot:
        st.session_state["ui_candidate_reverify_selected_case_ids"] = ()
        st.session_state["ui_candidate_reverify_selection_snapshot"] = None
        snapshot = _candidate_reverification_snapshot()
    report = st.session_state.get("ui_candidate_reverify_report")
    report_snapshot = st.session_state.get("ui_candidate_reverify_report_snapshot")
    if report is not None and report_snapshot != snapshot:
        if isinstance(report_snapshot, tuple) and isinstance(snapshot, tuple):
            stale_categories = _candidate_reverification_stale_categories(
                report_snapshot, snapshot
            )
            if stale_categories:
                st.session_state["ui_candidate_reverify_stale_notice"] = stale_categories
        st.session_state["ui_candidate_reverify_report"] = None
        st.session_state["ui_candidate_reverify_report_snapshot"] = None
    error_state = st.session_state.get("ui_candidate_reverify_error")
    if (
        isinstance(error_state, tuple)
        and len(error_state) >= 1
        and error_state[0] != snapshot
    ):
        st.session_state["ui_candidate_reverify_error"] = None
    st.session_state["ui_candidate_reverify_current_snapshot"] = snapshot
    st.session_state["ui_candidate_reverify_eligible_case_ids"] = tuple(
        case.case_id for _, case, _ in eligible
    )


def _on_candidate_reverify_selection_changed(case_id: str, widget_key: str) -> None:
    """Persist a user case-selection decision independently of widget lifetime."""
    selected = list(st.session_state.get("ui_candidate_reverify_selected_case_ids", ()))
    if st.session_state.get(widget_key, False):
        if case_id not in selected:
            selected.append(case_id)
    else:
        selected = [selected_id for selected_id in selected if selected_id != case_id]
    st.session_state["ui_candidate_reverify_selected_case_ids"] = tuple(selected)
    st.session_state["ui_candidate_reverify_selection_snapshot"] = (
        _candidate_reverification_snapshot()
    )


def _on_candidate_reverify_expectation_changed(
    case_id: str,
    case_fingerprint: tuple,
    proposal_index: int,
    widget_key: str,
) -> None:
    """Persist explicit expectation approval against one proposal identity."""
    decisions = dict(
        st.session_state.get("ui_candidate_reverify_expectation_approval_decisions", {})
    )
    decisions[case_id] = {
        "proposal_index": proposal_index,
        "case_fingerprint": case_fingerprint,
        "approved": bool(st.session_state.get(widget_key, False)),
    }
    st.session_state["ui_candidate_reverify_expectation_approval_decisions"] = decisions
    st.session_state["ui_candidate_reverify_selection_snapshot"] = (
        _candidate_reverification_snapshot()
    )


def _render_candidate_reverification_controls() -> None:
    """Render only the selection and explicit execution controls for Issue 16."""
    st.markdown(
        '<div class="composer-title">Candidate design re-verification</div>',
        unsafe_allow_html=True,
    )
    st.caption(
        "Select current test cases to run against both the original baseline and candidate design. "
        "AI-proposed expectations remain advisory unless you explicitly approve them here."
    )

    eligible = _candidate_reverification_eligible_cases()
    eligible_ids = tuple(case.case_id for _, case, _ in eligible)
    selected_ids = tuple(st.session_state.get("ui_candidate_reverify_selected_case_ids", ()))
    decisions = st.session_state.get("ui_candidate_reverify_expectation_approval_decisions", {})
    for source_kind, case, identity in eligible:
        source_label = "AI proposal" if source_kind == "ai_proposal" else "Uploaded testbench"
        select_key = f"ui_candidate_reverify_select_{identity}_{case.case_id}"
        st.session_state[select_key] = case.case_id in selected_ids
        st.checkbox(
            f"{case.name} ({source_label}) · {case.case_id}",
            key=select_key,
            on_change=_on_candidate_reverify_selection_changed,
            args=(case.case_id, select_key),
        )

        if (
            source_kind == "ai_proposal"
            and case.expected is not None
            and case.expected.origin is ExpectationOrigin.AI_PROPOSED
        ):
            fingerprint = _candidate_reverification_case_fingerprint(case)
            decision = decisions.get(case.case_id, {}) if isinstance(decisions, dict) else {}
            is_approved = (
                isinstance(decision, dict)
                and decision.get("proposal_index") == identity
                and decision.get("case_fingerprint") == fingerprint
                and decision.get("approved") is True
            )
            approval_key = f"ui_candidate_reverify_approve_{identity}_{case.case_id}"
            st.session_state[approval_key] = is_approved
            st.checkbox(
                f"Explicitly approve proposed expectations for {case.name}",
                key=approval_key,
                on_change=_on_candidate_reverify_expectation_changed,
                args=(case.case_id, fingerprint, identity, approval_key),
            )

    if not eligible:
        st.info("No current, valid verification cases are available for re-verification.")
    baseline_sources = tuple(st.session_state.get("design_sources", ()))
    candidate_sources = tuple(st.session_state.get("candidate_design_sources", ()))
    if not baseline_sources:
        st.info("Add baseline design sources in Workspace before re-verification.")
    if not candidate_sources:
        st.info("Add candidate design sources above before re-verification.")

    current_snapshot = _candidate_reverification_snapshot()
    selection_snapshot = st.session_state.get("ui_candidate_reverify_selection_snapshot")
    selected_cases = tuple(
        case for _, case, _ in eligible if case.case_id in selected_ids
    )
    selection_is_current = bool(selected_ids) and selection_snapshot == current_snapshot
    can_run = (
        bool(baseline_sources)
        and bool(candidate_sources)
        and bool(selected_cases)
        and len(selected_ids) == len(set(selected_ids))
        and all(case_id in eligible_ids for case_id in selected_ids)
        and selection_is_current
    )
    if selected_ids and not selection_is_current:
        st.warning("The selected cases or design inputs changed. Review the current selections before running again.")

    if st.button(
        "Re-verify selected cases",
        key="ui_candidate_reverify_run",
        type="primary",
        disabled=not can_run,
    ):
        fresh_snapshot = _candidate_reverification_snapshot()
        current_eligible = _candidate_reverification_eligible_cases()
        current_by_id = {case.case_id: case for _, case, _ in current_eligible}
        current_selected = tuple(current_by_id[case_id] for case_id in selected_ids if case_id in current_by_id)
        if (
            fresh_snapshot != selection_snapshot
            or len(current_selected) != len(selected_ids)
            or len(selected_ids) != len(set(selected_ids))
        ):
            st.session_state["ui_candidate_reverify_error"] = (
                fresh_snapshot,
                "stale_or_invalid_selection",
                "The selected cases or inputs are no longer current. Review the available cases and try again.",
            )
            return

        approved_ids = tuple(
            case.case_id
            for _, case, identity in current_eligible
            if case.case_id in selected_ids
            and case.expected is not None
            and case.expected.origin is ExpectationOrigin.AI_PROPOSED
            and isinstance(decisions, dict)
            and isinstance(decisions.get(case.case_id), dict)
            and decisions[case.case_id].get("proposal_index") == identity
            and decisions[case.case_id].get("case_fingerprint")
            == _candidate_reverification_case_fingerprint(case)
            and decisions[case.case_id].get("approved") is True
        )
        st.session_state["ui_candidate_reverify_error"] = None
        try:
            with st.spinner("Re-verifying selected cases against baseline and candidate designs..."):
                report = reverify_candidate_design(
                    baseline_sources,
                    candidate_sources,
                    current_selected,
                    approved_expectation_case_ids=approved_ids,
                )
        except AIControllerError as exc:
            st.session_state["ui_candidate_reverify_report"] = None
            st.session_state["ui_candidate_reverify_report_snapshot"] = None
            st.session_state["ui_candidate_reverify_error"] = (
                fresh_snapshot,
                exc.category,
                str(exc),
            )
        except Exception:
            st.session_state["ui_candidate_reverify_report"] = None
            st.session_state["ui_candidate_reverify_report_snapshot"] = None
            st.session_state["ui_candidate_reverify_error"] = (
                fresh_snapshot,
                "verification_failure",
                "Candidate re-verification could not complete. Review the inputs and tool availability, then try again.",
            )
        else:
            st.session_state["ui_candidate_reverify_report"] = report
            st.session_state["ui_candidate_reverify_report_snapshot"] = fresh_snapshot
            st.session_state["ui_candidate_reverify_stale_notice"] = ()
            st.session_state["ui_candidate_reverify_error"] = None

    report = st.session_state.get("ui_candidate_reverify_report")
    report_snapshot = st.session_state.get("ui_candidate_reverify_report_snapshot")
    if report is not None and report_snapshot == _candidate_reverification_snapshot():
        comparisons = tuple(report.comparisons)
        counts = _comparison_summary_counts(comparisons)
        st.markdown('<div class="section-heading section-heading-spaced">Baseline vs candidate</div>', unsafe_allow_html=True)
        st.caption("Counts use the existing comparison classification and actual baseline/candidate outcomes. Unchanged counts include only explicit pass-to-pass or fail-to-fail results.")
        metric_columns = st.columns(5)
        metric_columns[0].metric("Unchanged passing", counts["unchanged_passing"])
        metric_columns[1].metric("Unchanged failing", counts["unchanged_failing"])
        metric_columns[2].metric("Improvements", counts["improvement"])
        metric_columns[3].metric("Regressions", counts["regression"])
        metric_columns[4].metric("Not evaluable", counts["not_evaluable"])
        for comparison in comparisons:
            baseline_outcome = (
                comparison.baseline.outcome.value
                if comparison.baseline is not None
                and comparison.baseline.outcome is not None
                else "unavailable"
            )
            candidate_outcome = (
                comparison.candidate.outcome.value
                if comparison.candidate is not None
                and comparison.candidate.outcome is not None
                else "unavailable"
            )
            title = f"{comparison.case_id} · {comparison.kind.value.replace('_', ' ').title()}"
            with st.expander(title):
                st.markdown(f"**Classification:** `{comparison.kind.value.upper()}`")
                st.markdown(f"**Comparison reason:** {comparison.reason}")
                if comparison.kind is ComparisonKind.UNCHANGED:
                    st.info(
                        "UNCHANGED means both designs have the same verification outcome category. "
                        "Compiler diagnostics, simulation logs, and other tool evidence may still differ."
                    )
                elif comparison.kind is ComparisonKind.NOT_EVALUABLE:
                    st.info(
                        "This comparison could not be evaluated from the available verification outcomes. "
                        "The reason above describes the missing or inconclusive evidence."
                    )

                baseline_column, candidate_column = st.columns(2)
                for column, label, outcome, result in (
                    (baseline_column, "Baseline design", baseline_outcome, comparison.baseline),
                    (candidate_column, "Candidate design", candidate_outcome, comparison.candidate),
                ):
                    with column:
                        st.markdown(f"#### {label}")
                        st.markdown(f"**Verification outcome:** `{outcome.replace('_', ' ').title()}`")
                        if result is None:
                            st.warning("Verification result unavailable; no pass or fail outcome is available.")
                            st.info("Compiler evidence unavailable.")
                            st.info("Simulation evidence unavailable.")
                        else:
                            _render_case_result(result, show_unavailable_evidence=True)
    elif report is None:
        stale_categories = st.session_state.get("ui_candidate_reverify_stale_notice", ())
        if stale_categories:
            st.warning(
                "The previous comparison is stale because these inputs changed: "
                f"{', '.join(stale_categories)}. Run candidate re-verification again to create a current comparison."
            )
        if not st.session_state.get("design_sources", ()):
            st.info("Add baseline design sources before a comparison can be created.")
        elif not st.session_state.get("candidate_design_sources", ()):
            st.info("Add candidate design sources and run re-verification to see a comparison.")
        else:
            st.info("No current comparison is available. Select eligible cases and run candidate re-verification first.")
    error_state = st.session_state.get("ui_candidate_reverify_error")
    if error_state is not None and error_state[0] == _candidate_reverification_snapshot():
        _, category, message = error_state
        st.error(f"{category.replace('_', ' ').title()}: {message}")


def _render_case_result(result, *, show_unavailable_evidence: bool = False) -> None:
    """Show outcome and retain the underlying tool evidence in one place."""
    if result.outcome is None:
        st.warning("Verification outcome unavailable; no pass or fail outcome is available.")
    elif result.outcome is CaseOutcome.EXPECTATIONS_SATISFIED:
        st.success("Verification passed: the simulation completed and user-provided expectations matched.")
    elif result.outcome is CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS:
        st.warning("Simulation completed. Verification is not assessed because no expected output was supplied.")
    elif result.outcome is CaseOutcome.EXPECTATIONS_FAILED:
        st.error("Verification failed: actual simulation output did not match the supplied expectations.")
    elif result.outcome is CaseOutcome.COMPILE_FAILED:
        st.error("Compilation failed; simulation was not attempted.")
    elif result.outcome is CaseOutcome.SIMULATION_FAILED:
        st.error("Simulation failed or could not start. Compilation status is reported separately.")
    elif result.outcome is CaseOutcome.INVALID_CASE:
        st.error("The verification inputs were invalid.")

    if result.compilation is not None:
        with st.expander("Compilation evidence", expanded=result.outcome is CaseOutcome.COMPILE_FAILED):
            render_compilation_result(result.compilation)
    elif show_unavailable_evidence:
        st.info("Compiler evidence unavailable.")
    if result.simulation is not None:
        with st.expander("Simulation evidence", expanded=True):
            render_simulation_result(result.simulation)
            render_waveforms(result.waveforms, result.waveform_errors)
    elif show_unavailable_evidence:
        st.info("Simulation evidence unavailable.")
    if result.diagnostics is not None:
        with st.expander("Diagnostic report"):
            render_diagnostic_report(result.diagnostics)
    for error in result.errors:
        st.error(error)


def _render_sidebar() -> str:
    """Render compact project navigation and current file inventory."""
    with st.sidebar:
        st.image(str(_LOGO_PATH), width=210)
        st.markdown(
            '<div class="brand-lockup"><small>VERILOG WORKSPACE</small></div>',
            unsafe_allow_html=True,
        )
        project_name = st.session_state.get("ui_project_name", "Untitled design").strip() or "Untitled design"
        selected_project = st.selectbox(
            "Project",
            (project_name,),
            index=0,
            key="ui_project_selector",
            label_visibility="collapsed",
        )
        st.session_state["ui_project_name"] = selected_project
        st.markdown('<div class="sidebar-section-label">NAVIGATION</div>', unsafe_allow_html=True)
        selected_nav = st.radio(
            "Project navigation",
            tuple(label for label, _ in _NAV_ITEMS),
            label_visibility="collapsed",
            key="ui_page",
        )
        page = dict(_NAV_ITEMS)[selected_nav]

        design_sources = st.session_state.get("design_sources", ())
        testbench_sources = st.session_state.get("testbench_sources", ())
        candidate_sources = st.session_state.get("candidate_design_sources", ())
        st.markdown('<div class="sidebar-section-label">PROJECT FILES</div>', unsafe_allow_html=True)
        st.markdown('<div class="file-group-title">Design sources</div>', unsafe_allow_html=True)
        if design_sources:
            for source in design_sources:
                st.markdown(
                    f'<div class="file-row"><span class="file-type">{escape(source.filename.rsplit(".", 1)[-1].upper())}</span>'
                    f'<code>{escape(source.filename)}</code></div>',
                    unsafe_allow_html=True,
                )
        else:
            st.markdown('<div class="file-empty">No design files</div>', unsafe_allow_html=True)
        st.markdown('<div class="file-group-title file-group-spaced">Candidate design</div>', unsafe_allow_html=True)
        if candidate_sources:
            for source in candidate_sources:
                st.markdown(
                    f'<div class="file-row"><span class="file-type file-type-muted">{escape(source.filename.rsplit(".", 1)[-1].upper())}</span>'
                    f'<code>{escape(source.filename)}</code></div>',
                    unsafe_allow_html=True,
                )
        else:
            st.markdown('<div class="file-empty">No candidate files</div>', unsafe_allow_html=True)
        st.markdown('<div class="file-group-title file-group-spaced">Testbench & support</div>', unsafe_allow_html=True)
        if testbench_sources:
            for source in testbench_sources:
                st.markdown(
                    f'<div class="file-row"><span class="file-type file-type-muted">{escape(source.filename.rsplit(".", 1)[-1].upper())}</span>'
                    f'<code>{escape(source.filename)}</code></div>',
                    unsafe_allow_html=True,
                )
        else:
            st.markdown('<div class="file-empty">No testbench files</div>', unsafe_allow_html=True)

        st.markdown('<div class="sidebar-note">Local project<br/>Files stay in this session</div>', unsafe_allow_html=True)
    return page


def _render_header(page: str) -> tuple[bool, bool]:
    """Render compact project context and tool readiness indicators."""
    project = st.session_state.get("ui_project_name", "Untitled design").strip() or "Untitled design"
    title_col, tool_col = st.columns([4, 2], vertical_alignment="center")
    with title_col:
        st.markdown(
            f'<div class="top-project"><span class="top-project-label">PROJECT</span>'
            f'<strong>{escape(project)}</strong><span class="top-page">/ {escape(page)}</span></div>',
            unsafe_allow_html=True,
        )
    with tool_col:
        compiler_ready = which("iverilog") is not None
        runtime_ready = which("vvp") is not None
        st.markdown(
            '<div class="tool-statuses">'
            f'<span class="tool-status {"ready" if compiler_ready else "missing"}"><i></i>Icarus</span>'
            f'<span class="tool-status {"ready" if runtime_ready else "missing"}"><i></i>VVP</span>'
            '</div>',
            unsafe_allow_html=True,
        )
    return False, False


def _render_workspace() -> tuple[tuple[SourceFile, ...], tuple[SourceFile, ...], tuple[str, ...], bool, bool]:
    """Render the welcoming, centered upload and action composer."""
    st.markdown('<div class="welcome-block"><h1>Welcome to LogicLens</h1>'
                '<p>Compile Verilog designs, run testbenches, and review evidence-backed results in one workspace.</p></div>',
                unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown('<div class="composer-title">Add your HDL files</div>', unsafe_allow_html=True)
        st.markdown('<div class="composer-subtitle">Keep design sources separate from testbench and support files.</div>', unsafe_allow_html=True)
        design_col, testbench_col = st.columns(2, gap="medium")
        with design_col:
            st.markdown('<div class="upload-kind"><span class="upload-kind-badge">RTL</span>'
                        '<span><strong>Design files</strong><small>Verilog and SystemVerilog modules</small></span></div>',
                        unsafe_allow_html=True)
            design_sources = _read_upload_group(
                "Choose RTL design files",
                key="design_sources",
                help_text="Choose one or more .v, .sv, .vh, or .svh design files.",
                preserve_on_navigation=True,
            )
            render_upload_errors(st.session_state["design_sources_errors"])
            render_source_summary("Selected design files", design_sources)
            if design_sources:
                st.button(
                    "Clear baseline sources",
                    key="ui_clear_baseline_sources",
                    on_click=_clear_upload_group,
                    args=("design_sources",),
                )
        with testbench_col:
            st.markdown('<div class="upload-kind"><span class="upload-kind-badge upload-kind-bench">TB</span>'
                        '<span><strong>Testbench & support</strong><small>Testbenches, helpers, and includes</small></span></div>',
                        unsafe_allow_html=True)
            testbench_sources = _read_upload_group(
                "Choose testbench/support files",
                key="testbench_sources",
                help_text="Choose testbenches and Verilog helper/include files (.v, .sv, .vh, .svh).",
            )
            render_upload_errors(st.session_state["testbench_sources_errors"])
            render_source_summary("Selected testbench/support files", testbench_sources)

        group_errors = validate_upload_groups(design_sources, testbench_sources)
        render_upload_errors(group_errors)
        st.markdown('<div class="action-caption">Run an explicit tool action on the files selected above.</div>', unsafe_allow_html=True)
        compile_col, verify_col = st.columns(2, gap="small")
        with compile_col:
            compile_clicked = st.button(
                "Compile design", type="secondary", key="workspace_compile",
                disabled=not design_sources or bool(group_errors), use_container_width=True,
            )
        with verify_col:
            verify_clicked = st.button(
                "Run verification", type="primary", key="workspace_verify",
                disabled=not design_sources or not testbench_sources or bool(group_errors), use_container_width=True,
            )

    with st.container(border=True):
        st.markdown('<div class="composer-title">Candidate design input</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="composer-subtitle">Keep candidate sources separate from the original baseline. Re-verification runs only after the explicit action below.</div>',
            unsafe_allow_html=True,
        )
        baseline_col, candidate_col = st.columns(2, gap="medium")
        with baseline_col:
            render_source_summary("Original workspace sources · baseline", design_sources)
        with candidate_col:
            candidate_sources = _read_candidate_upload_group()
            render_upload_errors(st.session_state["candidate_design_source_errors"])
            render_source_summary("Candidate design sources", candidate_sources)
            if candidate_sources:
                st.button(
                    "Clear candidate sources",
                    key="ui_clear_candidate_sources",
                    on_click=_clear_upload_group,
                    args=("candidate_design_sources", "candidate_design_source_errors"),
                )

    with st.container(border=True):
        _render_candidate_reverification_controls()

    if design_sources:
        with st.expander("Preview uploaded design source"):
            names = [source.filename for source in design_sources]
            selected_name = st.selectbox("Source file", names, key="ui_source_preview", label_visibility="collapsed")
            selected = next(source for source in design_sources if source.filename == selected_name)
            st.code(selected.content, language="verilog", line_numbers=True)

    with st.expander("Advanced configuration and expected outputs"):
        # Keep canonical configuration outside widget state: Streamlit removes a
        # widget's keyed state when its page is not rendered. Snapshots must still
        # be compared against the user's actual settings on Results/AI pages.
        widget_defaults = {
            "ui_design_top_module_input": ("design_top_module", ""),
            "ui_testbench_top_module_input": ("testbench_top_module", ""),
            "ui_compile_timeout_input": ("compile_timeout", 30.0),
            "ui_verification_timeout_input": ("verification_timeout", 30.0),
            "ui_verification_expectations_input": ("verification_use_expectations", False),
            "ui_verification_expected_lines_input": ("verification_expected_lines", ""),
            "ui_verification_expected_markers_input": ("verification_expected_markers", ""),
        }
        for widget_key, (config_key, default) in widget_defaults.items():
            st.session_state.setdefault(config_key, default)
            st.session_state.setdefault(widget_key, st.session_state[config_key])

        st.text_input(
            "Design top-level module (optional)",
            help="Used only by compile-only. Leave blank to omit Icarus -s.",
            key="ui_design_top_module_input",
        )
        st.text_input(
            "Testbench top-level module",
            placeholder="e.g. tb_counter",
            help="Must name a module declared in the testbench files.",
            key="ui_testbench_top_module_input",
        )
        st.session_state["design_top_module"] = st.session_state["ui_design_top_module_input"]
        st.session_state["testbench_top_module"] = st.session_state["ui_testbench_top_module_input"]
        compile_col, run_col = st.columns(2)
        with compile_col:
            st.number_input("Compile timeout (seconds)", min_value=0.1, step=1.0, key="ui_compile_timeout_input")
        with run_col:
            st.number_input("Verification timeout (seconds)", min_value=0.1, step=1.0, key="ui_verification_timeout_input")
        st.session_state["compile_timeout"] = st.session_state["ui_compile_timeout_input"]
        st.session_state["verification_timeout"] = st.session_state["ui_verification_timeout_input"]
        st.checkbox("Check expected stdout", key="ui_verification_expectations_input")
        st.session_state["verification_use_expectations"] = st.session_state["ui_verification_expectations_input"]
        expectations_enabled = st.session_state["verification_use_expectations"]
        st.text_area(
            "Expected exact output lines (one per line)",
            disabled=not expectations_enabled,
            key="ui_verification_expected_lines_input",
        )
        st.text_input(
            "Expected stdout markers (comma-separated)",
            disabled=not expectations_enabled,
            key="ui_verification_expected_markers_input",
        )
        st.session_state["verification_expected_lines"] = st.session_state["ui_verification_expected_lines_input"]
        st.session_state["verification_expected_markers"] = st.session_state["ui_verification_expected_markers_input"]
    return design_sources, testbench_sources, group_errors, compile_clicked, verify_clicked


def _render_compilation_action(design_sources, group_errors) -> None:
    design_top_module = st.session_state.get("design_top_module", "")
    timeout = st.session_state.get("compile_timeout", 30.0)
    if not design_sources:
        st.warning("Upload at least one design source file before compiling.")
        return
    if group_errors:
        render_upload_errors(group_errors)
        return
    with st.status("Preparing compilation...", expanded=True) as progress:
        try:
            result = compile_uploaded_sources(
                design_sources,
                top_module=design_top_module,
                timeout_seconds=timeout,
                progress_callback=lambda stage: _update_progress(progress, stage),
            )
        except UploadValidationError as exc:
            progress.update(label="Compilation inputs rejected", state="error")
            st.session_state["ui_compilation_result"] = None
            render_upload_errors(exc.errors)
        else:
            progress.update(
                label="Compilation completed" if result.succeeded else f"Compilation {result.status.value}",
                state="complete" if result.succeeded else "error",
            )
            st.session_state["ui_compilation_result"] = result
            st.session_state["ui_compilation_snapshot"] = (design_sources, design_top_module, timeout)


def _render_verification_action(design_sources, testbench_sources, group_errors) -> None:
    top_module = st.session_state.get("testbench_top_module", "")
    timeout = st.session_state.get("verification_timeout", 30.0)
    use_expectations = st.session_state.get("verification_use_expectations", False)
    expected_lines_text = st.session_state.get("verification_expected_lines", "")
    expected_markers_text = st.session_state.get("verification_expected_markers", "")
    expected_lines = tuple(line for line in expected_lines_text.splitlines() if line) if use_expectations else ()
    expected_markers = tuple(marker.strip() for marker in expected_markers_text.split(",") if marker.strip()) if use_expectations else ()
    if not design_sources or not testbench_sources:
        st.warning("Add at least one design source and one testbench/support file before running verification.")
        return
    if not top_module.strip():
        st.warning("Enter the testbench top-level module name before running verification.")
        return
    if group_errors:
        render_upload_errors(group_errors)
        return
    if use_expectations and not expected_lines and not expected_markers:
        st.warning("Add at least one expected line or marker, or turn off expected-output checking.")
        return

    snapshot = _verification_snapshot(
        design_sources, testbench_sources, top_module, timeout, expected_lines, expected_markers
    )
    with st.status("Preparing verification...", expanded=True) as progress:
        try:
            result = verify_uploaded_sources(
                design_sources,
                testbench_sources,
                top_module=top_module,
                timeout_seconds=timeout,
                expected_lines=expected_lines,
                expected_markers=expected_markers,
                progress_callback=lambda stage: _update_progress(progress, stage),
            )
        except UploadValidationError as exc:
            progress.update(label="Verification inputs rejected", state="error")
            st.session_state["ui_case_result"] = None
            render_upload_errors(exc.errors)
        else:
            successful_execution = result.outcome in (
                CaseOutcome.EXPECTATIONS_SATISFIED,
                CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS,
            )
            progress.update(
                label=f"Run finished: {result.outcome.value}",
                state="complete" if successful_execution else "error",
            )
            st.session_state["ui_case_result"] = result
            st.session_state["ui_verification_snapshot"] = snapshot


def _render_results() -> None:
    st.markdown('<div class="section-heading">Run Results</div>', unsafe_allow_html=True)
    compilation = st.session_state.get("ui_compilation_result")
    case_result = st.session_state.get("ui_case_result")
    if compilation is None and case_result is None:
        st.markdown(
            '<div class="empty-card"><strong>Nothing has run yet</strong>'
            '<span>Compilation and simulation evidence will appear here after you choose an action.</span></div>',
            unsafe_allow_html=True,
        )
        return
    latest_compilation = compilation or (case_result.compilation if case_result else None)
    latest_simulation = case_result.simulation if case_result else None
    compile_col, simulation_col = st.columns(2, gap="medium")
    with compile_col:
        with st.container(border=True):
            st.markdown('<div class="panel-heading">01 / COMPILATION</div>', unsafe_allow_html=True)
            if latest_compilation is None:
                st.markdown('<div class="compact-empty">No compile result yet.</div>', unsafe_allow_html=True)
            else:
                render_compilation_result(latest_compilation)
    with simulation_col:
        with st.container(border=True):
            st.markdown('<div class="panel-heading">02 / SIMULATION</div>', unsafe_allow_html=True)
            if latest_simulation is None:
                st.markdown('<div class="compact-empty">No simulation was run.</div>', unsafe_allow_html=True)
            else:
                render_simulation_result(latest_simulation)
                render_waveforms(case_result.waveforms, case_result.waveform_errors)

    if case_result is not None:
        st.markdown('<div class="section-heading section-heading-spaced">Verification assessment</div>', unsafe_allow_html=True)
        with st.container(border=True):
            render_case_overview(case_result)
            if case_result.errors:
                for error in case_result.errors:
                    st.error(error)
            if case_result.diagnostics is not None:
                render_diagnostic_report(case_result.diagnostics)

    compile_snapshot = st.session_state.get("ui_compilation_snapshot")
    if compilation is not None and compile_snapshot is not None:
        current = _current_compilation_snapshot()
        if compile_snapshot != current:
            st.caption("The compilation result belongs to an earlier input selection.")
    if case_result is not None and st.session_state.get("ui_verification_snapshot") is not None:
        current_verification = _current_verification_snapshot()
        if st.session_state["ui_verification_snapshot"] != current_verification:
            st.caption("The verification result belongs to earlier inputs.")


def _render_diagnostics() -> None:
    st.markdown('<div class="section-heading">Diagnostics</div>', unsafe_allow_html=True)
    result = st.session_state.get("ui_case_result")
    compilation = st.session_state.get("ui_compilation_result")
    if result is None and compilation is None:
        st.markdown(
            '<div class="empty-card"><strong>No diagnostics to review</strong>'
            '<span>Run a compile or testbench check to collect tool output and diagnostic evidence.</span></div>',
            unsafe_allow_html=True,
        )
        return
    compile_diagnostic, simulation_diagnostic = st.columns(2, gap="medium")
    with compile_diagnostic:
        with st.container(border=True):
            st.markdown('<div class="panel-heading">COMPILER OUTPUT</div>', unsafe_allow_html=True)
            compile_result = compilation or (result.compilation if result else None)
            if compile_result is None:
                st.caption("No compiler run is available.")
            elif compile_result.stderr or compile_result.stdout:
                if compile_result.stderr:
                    st.code(compile_result.stderr, language="text")
                if compile_result.stdout:
                    st.code(compile_result.stdout, language="text")
            else:
                st.caption("The compiler reported no additional output.")
    with simulation_diagnostic:
        with st.container(border=True):
            st.markdown('<div class="panel-heading">STRUCTURED DIAGNOSTICS</div>', unsafe_allow_html=True)
            if result is not None and result.diagnostics is not None:
                render_diagnostic_report(result.diagnostics)
            else:
                st.caption("No simulation diagnostic report is available yet.")


def _render_verification() -> None:
    st.markdown('<div class="section-heading">Verification assessment</div>', unsafe_allow_html=True)
    result = st.session_state.get("ui_case_result")
    if result is None:
        st.markdown(
            '<div class="empty-card"><strong>No verification run yet</strong>'
            '<span>Select a testbench top-level module in Workspace, then use Run testbench.</span></div>',
            unsafe_allow_html=True,
        )
        return
    with st.container(border=True):
        render_case_overview(result)
        if result.outcome is CaseOutcome.EXPECTATIONS_SATISFIED:
            st.success("Expected output matched the actual simulator output.")
        elif result.outcome is CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS:
            st.warning("Execution completed, but no expected output was supplied. This is not a verified pass.")
        elif result.outcome is CaseOutcome.EXPECTATIONS_FAILED:
            st.error("The simulator output did not match the supplied expected output.")
        elif result.outcome is CaseOutcome.COMPILE_FAILED:
            st.error("Compilation failed, so simulation was not attempted.")
        elif result.outcome is CaseOutcome.SIMULATION_FAILED:
            st.error("The VVP simulation failed or could not start.")
        else:
            st.error("Verification inputs were invalid.")
        st.caption("Status comes from Icarus Verilog, VVP, and supplied expected-output checks. AI does not determine it.")


def _render_ai_assistant() -> None:
    """Explain only compiler or verification results matching current inputs."""
    st.markdown('<div class="section-heading">AI Diagnostic Explanation</div>', unsafe_allow_html=True)
    st.info(
        "Gemini explanations are advisory. Compilation, simulation, and verification "
        "status continue to come from the tools and supplied expectations."
    )

    design_sources = st.session_state.get("design_sources", ())
    compilation_snapshot = _current_compilation_snapshot()
    verification_snapshot = _current_verification_snapshot()
    stored_compilation = st.session_state.get("ui_compilation_result")
    stored_case_result = st.session_state.get("ui_case_result")

    compilation_is_current = (
        stored_compilation is not None
        and st.session_state.get("ui_compilation_snapshot") == compilation_snapshot
    )
    verification_is_current = (
        stored_case_result is not None
        and st.session_state.get("ui_verification_snapshot") == verification_snapshot
    )
    compilation = stored_compilation if compilation_is_current else None
    case_result = stored_case_result if verification_is_current else None
    has_simulation_evidence = case_result is not None and case_result.simulation is not None
    has_case_compilation_evidence = case_result is not None and case_result.compilation is not None
    has_evidence = compilation is not None or has_case_compilation_evidence or has_simulation_evidence
    stale_compilation = stored_compilation is not None and not compilation_is_current
    stale_verification = stored_case_result is not None and not verification_is_current

    evidence_snapshot = (
        compilation_snapshot,
        verification_snapshot,
        compilation,
        case_result,
    )
    previous_snapshot = st.session_state.get("ui_ai_explanation_snapshot")
    if previous_snapshot is not None and previous_snapshot != evidence_snapshot:
        st.session_state["ui_ai_analysis"] = None
        st.session_state["ui_ai_explanation_error"] = None
        st.session_state["ui_ai_explanation_snapshot"] = None

    if stale_compilation or stale_verification:
        stale_kinds = []
        if stale_compilation:
            stale_kinds.append("compilation")
        if stale_verification:
            stale_kinds.append("verification/simulation")
        detail = " and ".join(stale_kinds)
        st.warning(
            f"Stored {detail} evidence belongs to earlier workspace inputs or configuration. "
            "It will not be sent to Gemini; rerun the relevant operation to refresh it."
        )

    if not has_evidence:
        if stale_compilation or stale_verification:
            st.warning("No current compiler or simulation evidence is available. Rerun Compile design or Run verification first.")
        else:
            st.markdown(
                '<div class="empty-card"><strong>No compiler or simulation evidence yet</strong>'
                '<span>Run Compile design or Run verification in Workspace before requesting an explanation.</span></div>',
                unsafe_allow_html=True,
            )

    if st.button(
        "Explain latest diagnostics",
        type="primary",
        key="ai_explain_diagnostics",
        disabled=not has_evidence,
    ):
        st.session_state["ui_ai_analysis"] = None
        st.session_state["ui_ai_explanation_error"] = None
        st.session_state["ui_ai_explanation_snapshot"] = evidence_snapshot
        with st.spinner("Preparing current tool evidence and requesting an AI explanation..."):
            try:
                st.session_state["ui_ai_analysis"] = explain_diagnostics(
                    tuple(design_sources),
                    compilation_result=compilation,
                    case_result=case_result,
                )
            except AIControllerError as exc:
                st.session_state["ui_ai_explanation_error"] = (exc.category, str(exc))
            except Exception:
                st.session_state["ui_ai_explanation_error"] = (
                    "provider_failure",
                    "The AI explanation could not be completed. Please try again.",
                )

    error = st.session_state.get("ui_ai_explanation_error")
    if error:
        category, message = error
        label = category.replace("_", " ").title()
        st.error(f"{label}: {message}")

    analysis = st.session_state.get("ui_ai_analysis")
    if analysis is not None:
        if st.session_state.get("ui_ai_explanation_snapshot") != evidence_snapshot:
            st.warning("This explanation belongs to earlier inputs. Request a fresh explanation for the current evidence.")
        else:
            render_ai_analysis(analysis)

    _render_ai_test_proposals()


_EXPECTATION_DECISIONS = (
    "Leave unapproved",
    "Approve for verification",
    "Reject proposed expectations",
)


def _render_ai_test_proposals() -> None:
    """Generate, review, and explicitly execute isolated AI test proposals."""
    st.markdown('<div class="section-heading section-heading-spaced">AI Test Proposals</div>', unsafe_allow_html=True)
    st.caption(
        "Generated cases are suggestions until you run them. They execute with their generated testbench "
        "and current design sources; workspace testbench/support uploads are not included."
    )

    st.session_state.setdefault("ui_ai_test_context", "")
    st.session_state.setdefault(
        "ui_ai_test_context_input", st.session_state["ui_ai_test_context"]
    )
    st.session_state.setdefault("ui_ai_test_proposals", ())
    st.session_state.setdefault("ui_ai_test_proposal_snapshots", ())
    st.session_state.setdefault("ui_ai_test_generation_error", None)
    st.session_state.setdefault("ui_ai_test_generation_error_snapshot", None)
    st.session_state.setdefault("ui_ai_test_run", None)
    st.session_state.setdefault("ui_ai_test_run_snapshot", None)
    st.session_state.setdefault("ui_ai_test_execution_error", None)
    st.session_state.setdefault("ui_ai_test_execution_error_snapshot", None)

    design_sources = tuple(st.session_state.get("design_sources", ()))
    design_context = st.text_area(
        "Optional design context for test generation",
        key="ui_ai_test_context_input",
        help="Describe intended behavior or test priorities. This context is advisory and is sent with the selected design source text.",
    )
    st.session_state["ui_ai_test_context"] = design_context
    generation_snapshot = (design_sources, design_context)
    if (
        st.session_state["ui_ai_test_generation_error"] is not None
        and st.session_state["ui_ai_test_generation_error_snapshot"] != generation_snapshot
    ):
        st.session_state["ui_ai_test_generation_error"] = None
        st.session_state["ui_ai_test_generation_error_snapshot"] = None

    if not design_sources:
        st.info("Upload at least one design source in Workspace before generating a test proposal.")
    if st.button(
        "Generate test proposal",
        key="ui_ai_test_generate",
        type="secondary",
        disabled=not design_sources,
    ):
        st.session_state["ui_ai_test_generation_error"] = None
        st.session_state["ui_ai_test_generation_error_snapshot"] = None
        try:
            proposal = generate_testbench_proposal(
                design_sources,
                design_context=design_context,
            )
            st.session_state["ui_ai_test_proposals"] = (
                *st.session_state["ui_ai_test_proposals"], proposal
            )
            st.session_state["ui_ai_test_proposal_snapshots"] = (
                *st.session_state["ui_ai_test_proposal_snapshots"], generation_snapshot
            )
        except AIControllerError as exc:
            st.session_state["ui_ai_test_generation_error"] = (exc.category, str(exc))
            st.session_state["ui_ai_test_generation_error_snapshot"] = generation_snapshot
        except Exception:
            st.session_state["ui_ai_test_generation_error"] = (
                "provider_failure", "The AI test proposal could not be generated. Please try again."
            )
            st.session_state["ui_ai_test_generation_error_snapshot"] = generation_snapshot

    generation_error = st.session_state.get("ui_ai_test_generation_error")
    if generation_error is not None:
        category, message = generation_error
        st.error(f"{category.replace('_', ' ').title()}: {message}")

    proposals = tuple(st.session_state["ui_ai_test_proposals"])
    proposal_snapshots = tuple(st.session_state["ui_ai_test_proposal_snapshots"])
    if not proposals:
        st.markdown(
            '<div class="empty-card"><strong>No test proposals yet</strong>'
            '<span>Generate a proposal to review an AI-suggested testbench and optional expectations.</span></div>',
            unsafe_allow_html=True,
        )

    current_ids = [
        proposal.case.case_id
        for proposal, snapshot in zip(proposals, proposal_snapshots)
        if snapshot == generation_snapshot
    ]
    duplicate_ids = {case_id for case_id in current_ids if current_ids.count(case_id) > 1}
    if duplicate_ids:
        st.warning(
            "Some current proposals share a case ID. Those proposals cannot be selected together or executed until you generate distinct case IDs."
        )

    for index, (proposal, snapshot) in enumerate(zip(proposals, proposal_snapshots)):
        is_stale = snapshot != generation_snapshot
        duplicate_id = not is_stale and proposal.case.case_id in duplicate_ids
        title = f"{proposal.case.name} · {proposal.case.case_id}"
        with st.expander(title, expanded=not is_stale):
            if is_stale:
                st.warning("This proposal was generated from different design sources or context. Generate a fresh proposal before execution.")
            elif duplicate_id:
                st.warning("This case ID is duplicated among current proposals, so this proposal is not executable.")
            render_test_proposal(proposal)
            st.checkbox(
                "Select this proposal for execution",
                key=f"ui_ai_test_selected_{index}",
                disabled=is_stale or duplicate_id,
            )
            expected = proposal.case.expected
            if expected is not None and expected.origin is ExpectationOrigin.AI_PROPOSED:
                st.radio(
                    "Expectation decision",
                    _EXPECTATION_DECISIONS,
                    key=f"ui_ai_test_expectation_decision_{index}",
                    disabled=is_stale or duplicate_id,
                    horizontal=True,
                )
                st.caption(
                    "Only ‘Approve for verification’ makes these proposed outputs eligible to affect the verification outcome."
                )

    selected_pairs = tuple(
        (index, proposal)
        for index, (proposal, snapshot) in enumerate(zip(proposals, proposal_snapshots))
        if snapshot == generation_snapshot
        and proposal.case.case_id not in duplicate_ids
        and st.session_state.get(f"ui_ai_test_selected_{index}", False)
    )
    selected_proposals = tuple(proposal for _, proposal in selected_pairs)
    expectation_decisions = tuple(
        (
            proposal.case.case_id,
            st.session_state.get(
                f"ui_ai_test_expectation_decision_{index}", _EXPECTATION_DECISIONS[0]
            ),
        )
        for index, proposal in selected_pairs
        if proposal.case.expected is not None
        and proposal.case.expected.origin is ExpectationOrigin.AI_PROPOSED
    )
    approved_ids = tuple(
        case_id
        for case_id, decision in expectation_decisions
        if decision == "Approve for verification"
    )
    execution_snapshot = (
        generation_snapshot,
        selected_proposals,
        expectation_decisions,
    )
    if (
        st.session_state["ui_ai_test_execution_error"] is not None
        and st.session_state["ui_ai_test_execution_error_snapshot"] != execution_snapshot
    ):
        st.session_state["ui_ai_test_execution_error"] = None
        st.session_state["ui_ai_test_execution_error_snapshot"] = None

    if st.button(
        "Run selected proposals",
        key="ui_ai_test_execute",
        type="primary",
        disabled=not selected_proposals,
    ):
        st.session_state["ui_ai_test_execution_error"] = None
        st.session_state["ui_ai_test_execution_error_snapshot"] = None
        st.session_state["ui_ai_test_run"] = None
        st.session_state["ui_ai_test_run_snapshot"] = execution_snapshot
        try:
            st.session_state["ui_ai_test_run"] = execute_test_proposals(
                design_sources,
                selected_proposals,
                approved_expectation_case_ids=approved_ids,
            )
        except AIControllerError as exc:
            st.session_state["ui_ai_test_execution_error"] = (exc.category, str(exc))
            st.session_state["ui_ai_test_execution_error_snapshot"] = execution_snapshot
        except Exception:
            st.session_state["ui_ai_test_execution_error"] = (
                "verification_failure", "The selected proposals could not be executed. Please review the inputs and try again."
            )
            st.session_state["ui_ai_test_execution_error_snapshot"] = execution_snapshot

    execution_error = st.session_state.get("ui_ai_test_execution_error")
    if execution_error is not None:
        category, message = execution_error
        st.error(f"{category.replace('_', ' ').title()}: {message}")

    run = st.session_state.get("ui_ai_test_run")
    if run is not None:
        st.markdown('<div class="section-heading section-heading-spaced">Proposal execution results</div>', unsafe_allow_html=True)
        if st.session_state.get("ui_ai_test_run_snapshot") != execution_snapshot:
            st.warning(
                "These results belong to an earlier design, proposal selection, or expectation decision. "
                "Run the current selection to refresh the evidence."
            )
        else:
            st.info("These outcomes come from the compiler, simulator, and explicitly approved expectations—not from AI proposal text.")
            render_verification_run(run)


def main() -> None:
    """Render the local engineering workspace and explicit tool actions."""
    st.set_page_config(page_title="LogicLens", page_icon=str(_FAVICON_PATH), layout="wide")
    st.markdown(f"<style>{APP_CSS}</style>", unsafe_allow_html=True)
    st.session_state.setdefault("design_sources", ())
    st.session_state.setdefault("testbench_sources", ())
    st.session_state.setdefault("design_sources_errors", ())
    st.session_state.setdefault("testbench_sources_errors", ())
    st.session_state.setdefault("candidate_design_sources", ())
    st.session_state.setdefault("candidate_design_source_errors", ())
    _sync_candidate_reverification_state()
    page = _render_sidebar()

    compile_clicked, verify_clicked = _render_header(page)
    st.markdown('<div class="top-rule"></div>', unsafe_allow_html=True)

    design_sources = st.session_state.get("design_sources", ())
    testbench_sources = st.session_state.get("testbench_sources", ())
    group_errors = validate_upload_groups(design_sources, testbench_sources)
    if page == "Workspace":
        design_sources, testbench_sources, group_errors, compile_clicked, verify_clicked = _render_workspace()
    elif page == "Run Results":
        _render_results()
    elif page == "Diagnostics":
        _render_diagnostics()
    elif page == "Verification":
        _render_verification()
    elif page == "AI Assistant":
        _render_ai_assistant()

    _sync_candidate_reverification_state()
    if compile_clicked:
        _render_compilation_action(design_sources, group_errors)
        latest_compilation = st.session_state.get("ui_compilation_result")
        if latest_compilation is not None:
            st.markdown('<div class="section-heading section-heading-spaced">Compilation result</div>', unsafe_allow_html=True)
            render_compilation_result(latest_compilation)
    if verify_clicked:
        _render_verification_action(design_sources, testbench_sources, group_errors)
        latest_case_result = st.session_state.get("ui_case_result")
        if latest_case_result is not None:
            st.markdown('<div class="section-heading section-heading-spaced">Verification result</div>', unsafe_allow_html=True)
            _render_case_result(latest_case_result)
        _sync_candidate_reverification_state()

    st.markdown('<div class="footer-note">Local-first workflow · Icarus Verilog + VVP · evidence-based verification</div>', unsafe_allow_html=True)


if __name__ == "__main__":
    main()
