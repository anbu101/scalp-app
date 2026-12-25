from fastapi import APIRouter, Query
from app.utils.selection_persistence import load_selection
from app.api.standard_view import for_licence   # ── UI_SAY_IT_20261225 ── (TD-356) rules stay out for a standard licence

router = APIRouter(prefix="/selection", tags=["Selection"])


@router.get("/current")
@for_licence
def get_current_selection(
    strategy_id: str = Query(..., description="Strategy ID")
):
    return load_selection(strategy_id)
