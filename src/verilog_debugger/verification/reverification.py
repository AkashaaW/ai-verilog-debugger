"""Baseline/candidate re-verification and evidence-based outcome comparison."""

from __future__ import annotations

from verilog_debugger.verification.models import (
    CaseComparison,
    CaseOutcome,
    CaseResult,
    ComparisonKind,
    ReverificationReport,
    SourceFile,
    VerificationCase,
)
from verilog_debugger.verification.runner import run_verification


def _compare(
    case_id: str,
    baseline: CaseResult | None,
    candidate: CaseResult | None,
) -> CaseComparison:
    non_evaluable = {CaseOutcome.INVALID_CASE, CaseOutcome.COMPLETED_WITHOUT_EXPECTATIONS}
    if baseline is None or candidate is None:
        return CaseComparison(case_id, ComparisonKind.NOT_EVALUABLE, baseline, candidate, "A result is missing.")
    if baseline.outcome in non_evaluable or candidate.outcome in non_evaluable:
        return CaseComparison(
            case_id, ComparisonKind.NOT_EVALUABLE, baseline, candidate,
            "The case was invalid or had no approved expected-output evidence.",
        )
    if baseline.outcome is candidate.outcome:
        return CaseComparison(
            case_id,
            ComparisonKind.UNCHANGED,
            baseline,
            candidate,
            f"Both runs have the same outcome category ({baseline.outcome.value}); compiler and simulator evidence may differ.",
        )
    if candidate.outcome is CaseOutcome.EXPECTATIONS_SATISFIED:
        return CaseComparison(case_id, ComparisonKind.IMPROVEMENT, baseline, candidate, "Candidate satisfied approved expectations after the baseline did not.")
    if baseline.outcome is CaseOutcome.EXPECTATIONS_SATISFIED:
        return CaseComparison(case_id, ComparisonKind.REGRESSION, baseline, candidate, "Candidate no longer satisfied approved expectations.")
    return CaseComparison(
        case_id, ComparisonKind.NOT_EVALUABLE, baseline, candidate,
        "Both runs failed, but the failure modes differ and do not establish an improvement or regression.",
    )


def reverify_designs(
    *,
    original_sources: tuple[SourceFile, ...],
    proposed_sources: tuple[SourceFile, ...],
    cases: tuple[VerificationCase, ...],
) -> ReverificationReport:
    """Run the same cases independently against original and proposed source text."""
    baseline = run_verification(original_sources, cases)
    candidate = run_verification(proposed_sources, cases)
    comparisons = tuple(
        _compare(
            case.case_id if isinstance(case.case_id, str) else repr(case.case_id),
            baseline_result,
            candidate_result,
        )
        for case, baseline_result, candidate_result in zip(
            cases, baseline.case_results, candidate.case_results, strict=True
        )
    )
    return ReverificationReport(baseline, candidate, comparisons)

