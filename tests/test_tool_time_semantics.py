
import pytest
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


@pytest.fixture
def parcel():
    from envs.tools.ParcelCarrierOperationsDesk import ParcelCarrierOperationsDesk

    model = ParcelCarrierOperationsDesk({}).config.model_dump()
    warehouse = next(iter(model["warehouses"].values()))
    warehouse["address"].update(city_locality="Portland", state_province="OR", country_code="US")
    model["warehouses"] = {"whs_home_001": {**warehouse, "warehouse_id": "whs_home_001"}}
    model["current_time"] = "2026-08-04T13:00:00Z"
    model["labels"] = {"lab_1002": {"label_id": "lab_1002", "status": "completed", "shipment_id": ""}}
    return ParcelCarrierOperationsDesk(model)


@pytest.mark.parametrize("window", [
    {"start_at": "2026-08-06T20:00:00Z", "end_at": "2026-08-06T22:00:00Z"},
    {"start_at": "2026-08-06T13:00:00-07:00", "end_at": "2026-08-06T15:00:00-07:00"},
    {"start_at": "2026-12-06T21:00:00Z", "end_at": "2026-12-06T23:00:00Z"},
])
def test_equivalent_instants_and_winter_offset_reach_the_local_cutoff(parcel, window):
    result = parcel.create_pickup(warehouse_id="whs_home_001", carrier_id="car_ups",
                                  labels=["lab_1002"], pickup_window=window)
    assert result["status"] == "scheduled"


@pytest.mark.parametrize("window", [
    {"start_at": "2026-08-06T22:00:00Z", "end_at": "2026-08-06T22:01:00Z"},
    {"start_at": "2026-08-06T20:00:00Z", "end_at": "2026-08-06T22:00:00.000001Z"},
    {"start_at": "2026-08-06T22:00:00+00:00", "end_at": "2026-08-06T08:01:00-14:00"},
])
def test_offset_cannot_disguise_an_after_cutoff_instant(parcel, window):
    result = parcel.create_pickup(warehouse_id="whs_home_001", carrier_id="car_ups",
                                  labels=["lab_1002"], pickup_window=window)
    assert result["error_code"] == "pickup_after_cutoff"
    assert not parcel.config.pickups


def test_reversed_window_is_rejected_before_record_creation(parcel):
    result = parcel.create_pickup(warehouse_id="whs_home_001", carrier_id="car_ups", labels=["lab_1002"],
                                  pickup_window={"start_at": "2026-08-06T20:00:00Z",
                                                 "end_at": "2026-08-06T19:00:00Z"})
    assert result["error_code"] == "field_validation_error"
    assert not parcel.config.pickups


@pytest.mark.parametrize("city,state,end", [
    ("Louisville", "KY", "2026-08-06T19:00:00Z"),
    ("Austin", "TX", "2026-08-06T20:00:00Z"),
    ("Portland", "OR", "2026-08-06T22:00:00Z"),
])
def test_supported_warehouse_cutoff(parcel, city, state, end):
    address = parcel.config.warehouses["whs_home_001"].address
    address.city_locality, address.state_province = city, state
    result = parcel.create_pickup(warehouse_id="whs_home_001", carrier_id="car_ups", labels=["lab_1002"],
                                  pickup_window={"start_at": "2026-08-06T18:00:00Z", "end_at": end})
    assert result["status"] == "scheduled"


@pytest.mark.parametrize("window,passes", [
    ({"start_at": "2026-08-06T13:00:00-07:00", "end_at": "2026-08-06T15:00:00-07:00"}, True),
    ({"start_at": "2026-08-06T13:00:00", "end_at": "2026-08-06T15:00:00"}, False),
    ({"start_at": "2026-08-06T13:00:00-07:00", "end_at": "2026-08-06T15:00:00-06:00"}, False),
    ({"start_at": "2026-08-06T13:00:00-07:00", "end_at": "2026-08-07T13:00:00-07:00"}, False),
])
def test_other_warehouse_requires_a_consistent_explicit_local_offset(parcel, window, passes):
    parcel.config.warehouses["whs_home_001"].address.city_locality = "Other city"
    result = parcel.create_pickup(warehouse_id="whs_home_001", carrier_id="car_ups",
                                  labels=["lab_1002"], pickup_window=window)
    assert ("status" in result) is passes
