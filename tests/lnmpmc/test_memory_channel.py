"""lnmpmc's memory channel and reply slot — the finishing conditions of the design.

Order of sends is the order of receives; one message reaches one receiver; a closed channel refuses a send and hands
out what it still holds before it answers receivers with the refusal; a timeout is its own refusal; a reply slot is
filled once. Many senders and receivers running together lose and duplicate nothing. Importing the module in a fresh
interpreter loads none of lnmpmc's durable modules.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

import pytest

from lnmpmc.memory_channel import (
    ChannelClosed,
    ChannelFull,
    MemoryChannel,
    ReceiveTimedOut,
    ReplyAlreadyFilled,
    ReplySlot,
    ReplyTimedOut,
)

SRC = Path(__file__).resolve().parents[2] / "src"


def test_messages_are_received_in_the_order_they_were_sent() -> None:
    channel: MemoryChannel[int] = MemoryChannel("order")
    for number in range(5):
        channel.send(number)
    assert [channel.receive() for _ in range(5)] == [0, 1, 2, 3, 4]


def test_a_closed_channel_refuses_a_send_and_hands_out_what_it_holds_first() -> None:
    channel: MemoryChannel[str] = MemoryChannel("closing")
    channel.send("left")
    channel.close()
    channel.close()
    with pytest.raises(ChannelClosed):
        channel.send("late")
    assert channel.receive() == "left"
    with pytest.raises(ChannelClosed):
        channel.receive()


def test_a_receive_that_waits_too_long_is_refused_with_its_own_reason() -> None:
    channel: MemoryChannel[int] = MemoryChannel("quiet")
    with pytest.raises(ReceiveTimedOut):
        channel.receive(timeout=0.05)


def test_close_wakes_a_receiver_that_is_waiting() -> None:
    channel: MemoryChannel[int] = MemoryChannel("waiting")
    outcome: list = []

    def receiver() -> None:
        try:
            channel.receive()
        except ChannelClosed:
            outcome.append("closed")

    runner = threading.Thread(target=receiver)
    runner.start()
    channel.close()
    runner.join(timeout=2)
    assert outcome == ["closed"]


def test_many_senders_and_receivers_lose_and_duplicate_nothing() -> None:
    channel: MemoryChannel[tuple] = MemoryChannel("crowd")
    received: list = []
    lock = threading.Lock()

    def sender(who: int) -> None:
        for number in range(500):
            channel.send((who, number))

    def receiver() -> None:
        for _ in range(4 * 500 + 1):
            try:
                item = channel.receive()
            except ChannelClosed:
                return
            with lock:
                received.append(item)

    receivers = [threading.Thread(target=receiver) for _ in range(4)]
    senders = [threading.Thread(target=sender, args=(who,)) for who in range(4)]
    for thread in receivers + senders:
        thread.start()
    for thread in senders:
        thread.join()
    channel.close()
    for thread in receivers:
        thread.join(timeout=5)
    assert sorted(received) == sorted((who, number) for who in range(4) for number in range(500))
    assert len(received) == len(set(received)) == 2000


def test_a_reply_slot_is_filled_once_with_a_value_or_a_failure() -> None:
    slot: ReplySlot[int] = ReplySlot()
    slot.fill(7)
    assert slot.wait() == 7
    with pytest.raises(ReplyAlreadyFilled):
        slot.fail(RuntimeError("second"))
    failing: ReplySlot[int] = ReplySlot()
    failing.fail(LookupError("no such row"))
    with pytest.raises(LookupError):
        failing.wait()
    with pytest.raises(ReplyTimedOut):
        ReplySlot().wait(timeout=0.05)


def test_drain_takes_what_is_left() -> None:
    channel: MemoryChannel[int] = MemoryChannel("drain")
    channel.send(1)
    channel.send(2)
    assert channel.drain() == [1, 2] and len(channel) == 0


def test_a_bounded_channel_refuses_a_send_past_its_bound_and_keeps_what_it_holds() -> None:
    """a send that finds *max_pending* messages waiting is refused and appends nothing."""
    channel: MemoryChannel[int] = MemoryChannel("bounded", max_pending=2)
    assert channel.max_pending() == 2
    channel.send(1)
    channel.send(2)
    with pytest.raises(ChannelFull, match="bounded holds its 2 pending messages"):
        channel.send(3)
    assert len(channel) == 2
    assert channel.receive() == 1  # the refusal changed nothing: the order is the order of the accepted sends
    channel.send(4)  # a receive makes room again
    assert [channel.receive(), channel.receive()] == [2, 4]


def test_an_unbounded_channel_takes_any_number_and_a_bound_must_be_positive() -> None:
    channel: MemoryChannel[int] = MemoryChannel("unbounded")
    assert channel.max_pending() is None
    for number in range(5_000):
        channel.send(number)
    assert len(channel) == 5_000
    for wrong in (0, -1):
        with pytest.raises(ValueError, match="max_pending must be positive"):
            MemoryChannel("wrong", max_pending=wrong)


def test_a_closed_bounded_channel_still_refuses_as_closed() -> None:
    channel: MemoryChannel[int] = MemoryChannel("closed-bounded", max_pending=1)
    channel.send(1)
    channel.close()
    with pytest.raises(ChannelClosed):
        channel.send(2)
    assert channel.receive() == 1


def test_the_module_loads_none_of_the_durable_modules() -> None:
    probe = (
        "import sys; import lnmpmc.memory_channel; "
        "print(sorted(name for name in sys.modules if name.startswith('lnmpmc')))"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe], env={"PYTHONPATH": str(SRC)}, capture_output=True, encoding="utf-8", timeout=60
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "['lnmpmc', 'lnmpmc.memory_channel']"
