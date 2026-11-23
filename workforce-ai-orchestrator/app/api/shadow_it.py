from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.auth import Principal, require_role
from app.shadow_it.schemas import ScanResponse, ShadowDecisionRequest, ShadowFindingRecord
from app.shadow_it.service import decide_finding, query_findings, run_simulated_scan

router = APIRouter(prefix="/shadow-it", tags=["shadow-it"])
_read_role = Depends(require_role("IT", "SECURITY"))
_decision_role = Depends(require_role("IT", "SECURITY"))


@router.post("/scans", response_model=ScanResponse, status_code=status.HTTP_201_CREATED)
async def start_scan(_: Principal = _read_role):
    try:
        return await run_simulated_scan()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/findings", response_model=list[ShadowFindingRecord])
async def findings(
    status_filter: str | None = Query(default=None, alias="status"),
    risk: str | None = Query(default=None, pattern="^(LOW|MEDIUM|HIGH)$"),
    ai_tool: bool | None = None,
    _: Principal = _read_role,
):
    return await query_findings(status=status_filter, risk=risk, ai_tool=ai_tool)


@router.post("/findings/{finding_id}/decision", response_model=ShadowFindingRecord)
async def decide_shadow_finding(
    finding_id: UUID,
    request: ShadowDecisionRequest,
    principal: Principal = _decision_role,
):
    result = await decide_finding(finding_id, request.decision, principal.user_id, request.comment)
    if result is None:
        raise HTTPException(status_code=404, detail="Finding introuvable.")
    return result
