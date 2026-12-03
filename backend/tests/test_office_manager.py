from app.services.office_manager import OfficeCapacityError, OfficeManager


def test_office_manager_reserves_unique_positions(tmp_path):
    manager = OfficeManager(tmp_path)
    first = manager.position_for_index(0)
    second = manager.position_for_index(1)
    assert first != second


def test_office_manager_rejects_unknown_capacity(tmp_path):
    manager = OfficeManager(tmp_path, capacity=1)
    manager.position_for_index(0)
    try:
        manager.position_for_index(1)
    except OfficeCapacityError:
        pass
    else:
        raise AssertionError("expected capacity error")
