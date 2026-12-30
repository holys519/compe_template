"""Offline, single-plan rehearsal. No network, scheduler, file writes or real grants.

The caller supplies a simulated, authenticated approval observation and the combined
queue/history snapshot (None when unavailable). The ledger is a toy in-memory
mapping from Slurm comment to job ID. A value of None is an unresolved intent.
Production would need durable reservations, budget enforcement and a single writer.
"""

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class Approval:
    """last_success is the approval read time, independent of board sync."""

    plan_id: str
    last_success: datetime | None
    expires_at: datetime | None
    submit_allowed: bool = False
    stopped: bool = False
    readable: bool = True


@dataclass(frozen=True)
class Job:
    comment: str
    job_id: str
    finished: bool = False
    results_verified: bool = False


def comment(plan_id, request_id):
    """Use exactly this marker both before submit and in the mock scheduler."""
    if not all(re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", part) for part in (plan_id, request_id)):
        raise ValueError("Invalid plan or request ID")
    return f"compe:{plan_id}:{request_id}"


def valid_time(stamp):
    return isinstance(stamp, datetime) and stamp.utcoffset() is not None


def approval_state(grant, plan_id, now, ttl):
    if grant is None or grant.readable is not True:
        return "unavailable"
    if grant.stopped is True:
        return "stopped"
    if (grant.submit_allowed is not True or grant.stopped is not False
            or grant.plan_id != plan_id or not valid_time(grant.last_success)
            or not valid_time(grant.expires_at) or grant.last_success > now):
        return "unknown"
    if now >= grant.expires_at:
        return "expired"
    if now - grant.last_success >= ttl:
        return "stale"
    return "ok"


def simulate(plan_id, request_id, *, now, grant, ledger, jobs,
             analysis_allowed=False, ttl=timedelta(minutes=15), last_success=None,
             board_ok=None, pending=None):
    """Dry run for one request. Reconcile even when new submissions are blocked."""
    if not valid_time(now):
        raise ValueError("The observation time must include a time zone")
    key = comment(plan_id, request_id)
    state = approval_state(grant, plan_id, now, ttl)
    messages = {
        "unavailable": "承認元を読めません。以前の許可を再利用しません。",
        "unknown": "対象の計画と投入権限を確認できません。",
        "expired": "方針の期限が切れました。",
        "stopped": "人間の中止指示があります。",
        "stale": "承認情報の最終確認から有効時間を過ぎました。",
    }
    reasons = [] if state == "ok" else [messages[state]]
    observed = grant.last_success if grant and grant.plan_id == plan_id else None
    unmatched = missing = None
    if jobs is None:
        reasons.append("ジョブ一覧と履歴を照合できません。")
    else:
        prefix = f"compe:{plan_id}:"
        scope = [job for job in jobs if job.comment.startswith(prefix)]
        by_comment = defaultdict(list)
        for job in scope:
            by_comment[job.comment].append(job)
        # Changing request ID cannot bypass another outstanding intent. A known
        # receipt may have aged out of history, but still prevents its own retry.
        unresolved = {k for k, receipt in ledger.items() if k.startswith(prefix) and not receipt}
        unmatched = 0
        for ref in sorted(unresolved | by_comment.keys()):
            matches = by_comment.get(ref)
            if not matches:
                unmatched += 1
                reasons.append(f"{ref} の受理を確認できません。この計画の新規投入を保留します。")
            elif (len(matches) != 1 or not matches[0].job_id
                  or ledger.get(ref) not in (None, matches[0].job_id)):
                unmatched += 1
                ledger.setdefault(ref, None)
                reasons.append(f"{ref} の照合結果が複数、または受理記録と矛盾しています。")
            else:
                ledger[ref] = matches[0].job_id
        missing = sum(1 for job in scope if job.finished and not job.results_verified)
        if missing:
            reasons.append(f"終了後の集計が未確認のジョブが{missing}件あります。")

    # Reserve once, before the would-be handoff. Even a failed handoff must be
    # reconciled. A blank queue alone is never evidence that retrying is safe.
    submit = not reasons and key not in ledger
    if submit:
        ledger[key] = None
    return {
        "simulation": True,
        "comment": key,
        "job_id": ledger.get(key),
        "new_submissions": int(submit),
        "local_analysis": analysis_allowed is True,
        "sync": {
            "observed_at": now.isoformat(),
            "last_success": (last_success.isoformat()
                             if valid_time(last_success) and last_success <= now else None),
            "approval_observed_at": (observed.isoformat()
                                     if valid_time(observed) and observed <= now else None),
            "new_submissions": int(submit),
            "local_analysis": analysis_allowed is True,
            "board_ok": board_ok,
            "pending": pending if board_ok is True else None,
            "approval": state,
            "unmatched": unmatched,
            "missing_results": missing,
            "hold_reasons": reasons,
        },
    }


def demo():
    """Lost receipt and delayed visibility, stale approval read, missing results."""
    now = datetime.fromisoformat("2026-10-05T23:55:00+09:00")
    grant = Approval("P1", now - timedelta(hours=3), now + timedelta(days=1),
                     submit_allowed=True, readable=False)
    # R1 was accepted just before the client lost the receipt. It is not yet
    # visible in the snapshot. A different, completed job still lacks results.
    ledger = {comment("P1", "R1"): None, comment("P1", "R0"): "41"}
    jobs = [Job(comment("P1", "R0"), "41", finished=True)]
    return simulate("P1", "R1", now=now, grant=grant, ledger=ledger, jobs=jobs,
                    analysis_allowed=True, last_success=now - timedelta(hours=3), board_ok=False)


if __name__ == "__main__":
    print(json.dumps(demo(), ensure_ascii=False, indent=2))
