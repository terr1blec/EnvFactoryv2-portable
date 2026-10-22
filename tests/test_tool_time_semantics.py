from copy import deepcopy

from envs.tools.TravisCountyFireCommRetrofit import TravisCountyFireCommRetrofit


def test_get_distributor_order_is_read_only():
    environment = TravisCountyFireCommRetrofit({
        "current_time": "2026-07-07T09:00:00Z",
        "distributor_orders": {
            "ORD-FAC-1": {
                "order_id": "ORD-FAC-1",
                "po_id": "PO-TC-1",
                "distributor_id": "dist-adiglobal",
                "status": "processing",
                "placed_at": "2026-07-07T09:00:00Z",
            },
        },
    })
    before = deepcopy(environment.config.model_dump(mode="json"))

    result = environment.get_distributor_order("ORD-FAC-1")

    assert result["status"] == "processing"
    assert environment.config.model_dump(mode="json") == before
