"""TransitionTable: allowed moves, final statuses, and tables refused at construction."""

from enum import StrEnum

import pytest

from apps.common.transitions import TransitionTable
from apps.orders.models import Order
from apps.orders.status import TRANSITIONS as ORDER_TRANSITIONS
from apps.shipping.models import Shipment
from apps.shipping.services import TRANSITIONS as SHIPMENT_TRANSITIONS


class Light(StrEnum):
    RED = "red"
    GREEN = "green"
    OFF = "off"


def light_table(**changes):
    moves = {Light.RED: {Light.GREEN, Light.OFF}, Light.GREEN: {Light.RED}, Light.OFF: set()}
    moves.update(changes)
    return TransitionTable(Light, moves)


def test_allowed_and_forbidden_moves():
    table = light_table()

    assert table.allows(Light.RED, Light.GREEN)
    assert not table.allows(Light.GREEN, Light.OFF)
    assert table[Light.RED] == {Light.GREEN, Light.OFF}


def test_a_status_with_no_moves_is_final():
    assert light_table().final_statuses == {Light.OFF}


def test_a_status_left_out_of_the_table_is_refused():
    with pytest.raises(ValueError, match="No transitions listed for: off"):
        TransitionTable(Light, {Light.RED: {Light.GREEN}, Light.GREEN: {Light.RED}})


@pytest.mark.parametrize(
    "changes",
    [{"red": {"green", "blue"}}, {"blue": set()}],
    ids=["unknown-target", "unknown-source"],
)
def test_unknown_statuses_are_refused(changes):
    with pytest.raises(ValueError, match="Unknown statuses in the table: blue"):
        light_table(**changes)


@pytest.mark.parametrize(
    ("table", "statuses", "final"),
    [
        (ORDER_TRANSITIONS, Order.Status, {"delivered", "cancelled"}),
        (SHIPMENT_TRANSITIONS, Shipment.Status, {"delivered", "cancelled"}),
    ],
    ids=["orders", "shipments"],
)
def test_the_shops_tables_cover_every_status(table, statuses, final):
    for status in statuses:
        table[status]  # every status has an entry

    assert table.final_statuses == final
