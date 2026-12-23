from __future__ import annotations

from collections import deque
import threading
import time
import unittest

from mibuds_probe.client import ProtocolTimeout, RcspClient
from mibuds_probe.protocol import (
    ANC_LEVEL_COUNT,
    ANC_LEVEL_MAX,
    ConfigId,
    FindDeviceSide,
    Frame,
    FrameParser,
    MessageType,
    Opcode,
    READ_ONLY_CONFIG_IDS,
    RcspAncModes,
    SaferPlus,
    encode_anc_level,
    encode_find_device,
    encode_gesture_assignment,
    encode_noise_cycle,
    get_device_info,
    parse_anc_level,
    parse_gesture_assignments,
    parse_noise_cycle,
)


class FakeTransport:
    def __init__(self) -> None:
        self.sent = bytearray()
        self.incoming = deque()
        self.pending = deque()
        self.condition = threading.Condition()
        self.closed = False

    def sendall(self, data: bytes) -> None:
        with self.condition:
            self.sent.extend(data)
            self.condition.notify_all()

    def recv(self, length: int) -> bytes:
        with self.condition:
            if not self.incoming and not self.closed:
                self.condition.wait(0.05)
            if self.closed:
                return b""
            if not self.incoming:
                raise TimeoutError
            data = bytes(self.incoming.popleft())
            return data[:length]

    def close(self) -> None:
        with self.condition:
            self.closed = True
            self.condition.notify_all()

    def drop(self) -> None:
        self.close()

    def receive(self, frame: Frame) -> None:
        with self.condition:
            self.incoming.append(frame.encode())
            self.condition.notify_all()

    def wait_for_frame(self, timeout: float = 1.0) -> Frame:
        deadline = time.monotonic() + timeout
        parser = FrameParser()
        with self.condition:
            while time.monotonic() < deadline:
                if self.pending:
                    return self.pending.popleft()
                raw = bytes(self.sent)
                self.sent.clear()
                parser.append(raw)
                self.pending.extend(parser.drain())
                if self.pending:
                    return self.pending.popleft()
                self.condition.wait(deadline - time.monotonic())
        raise AssertionError("No frame sent")


class ProtocolTests(unittest.TestCase):
    def test_request_round_trip(self) -> None:
        frame = Frame(MessageType.PHONE_REQUEST, Opcode.GET_DEVICE_INFO, 7, get_device_info())
        self.assertEqual(Frame.decode(frame.encode()), frame)

    def test_response_round_trip(self) -> None:
        frame = Frame(MessageType.RESPONSE, Opcode.GET_CONFIG, 9, b"\x00\x2f\x01")
        self.assertEqual(Frame.decode(frame.encode()), frame)

    def test_parser_handles_partial_and_multiple_frames(self) -> None:
        first = Frame(MessageType.PHONE_REQUEST, Opcode.GET_DEVICE_INFO, 1, b"\xff" * 4)
        second = Frame(MessageType.RESPONSE, Opcode.GET_DEVICE_INFO, 1, b"\x01\x04\x12\x34")
        parser = FrameParser()
        raw = first.encode() + second.encode()
        parser.append(raw[:5])
        self.assertEqual(parser.drain(), [])
        parser.append(raw[5:17])
        parser.append(raw[17:])
        self.assertEqual(parser.drain(), [first, second])

    def test_parser_skips_bad_frame_boundary(self) -> None:
        valid = Frame(MessageType.RESPONSE, 0x02, 1, b"ok")
        raw = bytearray(valid.encode())
        raw[-1] = 0
        parser = FrameParser()
        parser.append(bytes(raw) + valid.encode())
        self.assertEqual(parser.drain(), [valid])

    def test_anc_level_codec(self) -> None:
        self.assertEqual(encode_anc_level(1, 9), b"\x01\x09")
        self.assertEqual(encode_anc_level(1, ANC_LEVEL_MAX), b"\x01\x13")
        self.assertEqual(parse_anc_level(b"\x01\x13"), (1, ANC_LEVEL_MAX))
        self.assertEqual(parse_anc_level(b"\x00\x00"), (0, 0))
        self.assertIsNone(parse_anc_level(b"\x01"))
        self.assertIsNone(parse_anc_level(b"\x01\x14"))
        self.assertIsNone(parse_anc_level(b"\x03\x01"))
        with self.assertRaises(ValueError):
            encode_anc_level(1, ANC_LEVEL_COUNT)
        with self.assertRaises(ValueError):
            encode_anc_level(1, -1)
        with self.assertRaises(ValueError):
            encode_anc_level(3, 0)

    def test_find_device_codec(self) -> None:
        self.assertEqual(int(ConfigId.FIND_DEVICE), 0x09)
        self.assertEqual(encode_find_device(True, int(FindDeviceSide.LEFT)), b"\x01\x01")
        self.assertEqual(encode_find_device(True, int(FindDeviceSide.RIGHT)), b"\x01\x02")
        self.assertEqual(encode_find_device(True, int(FindDeviceSide.BOTH)), b"\x01\x03")
        self.assertEqual(encode_find_device(False, int(FindDeviceSide.LEFT)), b"\x00\x01")
        self.assertEqual(encode_find_device(False, int(FindDeviceSide.RIGHT)), b"\x00\x02")
        self.assertEqual(encode_find_device(False, int(FindDeviceSide.BOTH)), b"\x00\x03")
        with self.assertRaises(ValueError):
            encode_find_device(True, 0)
        with self.assertRaises(ValueError):
            encode_find_device(False, 4)

    def test_gesture_config_ids(self) -> None:
        self.assertEqual(int(ConfigId.GESTURES), 0x02)
        self.assertEqual(int(ConfigId.NOISE_CYCLE), 0x0A)
        self.assertIn(ConfigId.GESTURES, READ_ONLY_CONFIG_IDS)
        self.assertIn(ConfigId.NOISE_CYCLE, READ_ONLY_CONFIG_IDS)

    def test_gesture_assignment_codec(self) -> None:
        self.assertEqual(encode_gesture_assignment(4, "left", 8), b"\x04\x08\xff")
        self.assertEqual(encode_gesture_assignment(4, "right", 1), b"\x04\xff\x01")
        self.assertEqual(encode_gesture_assignment(5, "left", 11), b"\x05\x0b\xff")
        self.assertEqual(encode_gesture_assignment(5, "right", 8), b"\x05\xff\x08")
        with self.assertRaises(ValueError):
            encode_gesture_assignment(9, "left", 8)
        with self.assertRaises(ValueError):
            encode_gesture_assignment(4, "both", 8)
        with self.assertRaises(ValueError):
            encode_gesture_assignment(4, "left", 11)
        with self.assertRaises(ValueError):
            encode_gesture_assignment(5, "left", 1)

    def test_parse_gesture_assignments(self) -> None:
        value = b"\x04\x08\x08\x01\x01\x01\x02\x03\x03\x03\x06\x06\x05\x0b\x0b"
        self.assertEqual(
            parse_gesture_assignments(value),
            {4: (8, 8), 1: (1, 1), 2: (3, 3), 3: (6, 6), 5: (11, 11)},
        )
        self.assertEqual(parse_gesture_assignments(b"\x04\x08\xff"), {4: (8, 0xFF)})
        with self.assertRaises(ValueError):
            parse_gesture_assignments(b"")
        with self.assertRaises(ValueError):
            parse_gesture_assignments(b"\x04\x08")
        with self.assertRaises(ValueError):
            parse_gesture_assignments(b"\x04\x08\x08\x04\x01\x01")

    def test_noise_cycle_codec(self) -> None:
        self.assertEqual(encode_noise_cycle("left", 0b110), b"\x06\xff")
        self.assertEqual(encode_noise_cycle("right", 0b111), b"\xff\x07")
        self.assertEqual(parse_noise_cycle(b"\x06\x06"), (6, 6))
        self.assertEqual(parse_noise_cycle(b"\x06\x06\x00"), (6, 6))
        with self.assertRaises(ValueError):
            parse_noise_cycle(b"\x06")
        with self.assertRaises(ValueError):
            encode_noise_cycle("left", 0b100)
        with self.assertRaises(ValueError):
            encode_noise_cycle("left", 0b000)
        with self.assertRaises(ValueError):
            encode_noise_cycle("left", 0b1000)
        with self.assertRaises(ValueError):
            encode_noise_cycle("both", 0b110)

    def test_safer_response_is_deterministic_and_sized(self) -> None:
        challenge = bytes(range(16))
        first = SaferPlus().compute_challenge_response(challenge)
        second = SaferPlus().compute_challenge_response(challenge)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 16)
        self.assertNotEqual(first, challenge)

    def test_safer_response_matches_pinned_vector(self) -> None:
        challenge = bytes(range(16))
        self.assertEqual(
            SaferPlus().compute_challenge_response(challenge).hex(),
            "8713913c41434e091cad794a1b5d95c4",
        )


class ClientTests(unittest.TestCase):
    def test_request_matches_opcode_and_type(self) -> None:
        transport = FakeTransport()
        client = RcspClient(transport, timeout=0.5)
        client.start()
        try:
            transport.receive(Frame(MessageType.EARBUDS_NOTIFY, Opcode.GET_CONFIG, 99, b"noise"))
            transport.receive(Frame(MessageType.RESPONSE, Opcode.GET_CONFIG, 7, b"\x00\x2f\x01"))
            response = client.request(Opcode.GET_CONFIG, b"\x00\x2f")
            self.assertEqual(response.payload, b"\x00\x2f\x01")
            sent = transport.wait_for_frame()
            self.assertEqual(sent.opcode, Opcode.GET_CONFIG)
            self.assertEqual(sent.type, MessageType.PHONE_REQUEST)
        finally:
            client.close()

    def test_control_methods_encode_expected_frames(self) -> None:
        transport = FakeTransport()
        client = RcspClient(transport)
        try:
            self.assertEqual(client.set_anc_mode(int(RcspAncModes.TRANSPARENCY)), 0)
            anc = transport.wait_for_frame()
            self.assertEqual(anc.type, MessageType.PHONE_REQUEST)
            self.assertEqual(anc.opcode, Opcode.SET_ANC)
            self.assertEqual(anc.payload, b"\x02\x04\x02")

            self.assertEqual(client.set_low_latency(True), 1)
            low_latency = transport.wait_for_frame()
            self.assertEqual(low_latency.opcode, Opcode.SET_CONFIG)
            self.assertEqual(low_latency.payload, b"\x03\x00\x2f\x01")

            self.assertEqual(client.set_anc_level(int(RcspAncModes.NOISE_CANCELLING), 9), 2)
            level = transport.wait_for_frame()
            self.assertEqual(level.opcode, Opcode.SET_CONFIG)
            self.assertEqual(level.payload, b"\x04\x00\x0b\x01\x09")

            self.assertEqual(client.set_find_device(True, int(FindDeviceSide.RIGHT)), 3)
            find_start = transport.wait_for_frame()
            self.assertEqual(find_start.opcode, Opcode.SET_CONFIG)
            self.assertEqual(find_start.payload, b"\x04\x00\x09\x01\x02")

            self.assertEqual(client.set_find_device(False, int(FindDeviceSide.RIGHT)), 4)
            find_stop = transport.wait_for_frame()
            self.assertEqual(find_stop.opcode, Opcode.SET_CONFIG)
            self.assertEqual(find_stop.payload, b"\x04\x00\x09\x00\x02")
        finally:
            client.close()

    def test_find_device_logs_protocol_markers(self) -> None:
        logs: list[str] = []
        transport = FakeTransport()
        client = RcspClient(transport, logger=logs.append)
        try:
            client.set_find_device(True, int(FindDeviceSide.BOTH))
            client.set_find_device(False, int(FindDeviceSide.BOTH))
        finally:
            client.close()
        self.assertIn("FIND start side=3", logs)
        self.assertIn("FIND stop", logs)

    def test_gesture_and_noise_cycle_methods(self) -> None:
        logs: list[str] = []
        transport = FakeTransport()
        client = RcspClient(transport, logger=logs.append)
        try:
            self.assertEqual(client.set_gesture(1, "left", 1), 0)
            gesture = transport.wait_for_frame()
            self.assertEqual(gesture.opcode, Opcode.SET_CONFIG)
            self.assertEqual(gesture.payload, b"\x05\x00\x02\x01\x01\xff")
            self.assertEqual(client.set_noise_cycle("right", 0b111), 1)
            noise_cycle = transport.wait_for_frame()
            self.assertEqual(noise_cycle.opcode, Opcode.SET_CONFIG)
            self.assertEqual(noise_cycle.payload, b"\x04\x00\x0a\xff\x07")
        finally:
            client.close()
        self.assertIn("GESTURE type=1 side=left action=1", logs)
        self.assertIn("NOISE CYCLE side=right mask=7", logs)

    def test_read_state_reads_adaptive_anc_config(self) -> None:
        transport = FakeTransport()
        client = RcspClient(transport, timeout=0.5)
        client.start()
        stop = threading.Event()
        requested_configs: list[int] = []

        def respond() -> None:
            while not stop.is_set():
                try:
                    frame = transport.wait_for_frame(timeout=0.1)
                except AssertionError:
                    continue
                if frame.opcode == Opcode.GET_RUN_INFO:
                    payload = b"\x02\x09\x01"
                elif frame.opcode == Opcode.GET_CONFIG:
                    config_id = frame.payload[1]
                    requested_configs.append(config_id)
                    payload = bytes((0, 0, config_id, 1))
                else:
                    payload = b""
                transport.receive(Frame(MessageType.RESPONSE, frame.opcode, frame.sequence, payload))

        responder = threading.Thread(target=respond, daemon=True)
        responder.start()
        try:
            state = client.read_state()
        finally:
            stop.set()
            responder.join(timeout=2)
            client.close()
        self.assertIn(int(ConfigId.ADAPTIVE_ANC), requested_configs)
        self.assertEqual(
            state["configs"]["0x25"],
            {"reported_id": int(ConfigId.ADAPTIVE_ANC), "value": "01"},
        )

    def test_read_run_info_only_requests_run_info(self) -> None:
        # Write operations refresh just the ANC mode after switching; that
        # path must not fan out into a full read_state() while the GUI
        # controls are disabled behind the busy flag.
        transport = FakeTransport()
        client = RcspClient(transport, timeout=0.5)
        client.start()
        try:
            transport.receive(Frame(MessageType.RESPONSE, Opcode.GET_RUN_INFO, 3, b"\x02\x09\x01"))
            run_info = client.read_run_info()
            self.assertEqual(run_info["anc_mode"], 1)
            sent = transport.wait_for_frame()
            self.assertEqual(sent.opcode, Opcode.GET_RUN_INFO)
            with self.assertRaises(AssertionError):
                transport.wait_for_frame(timeout=0.1)
        finally:
            client.close()

    def test_unexpected_disconnect_notifies(self) -> None:
        transport = FakeTransport()
        disconnected = threading.Event()
        reasons: list[str] = []
        client = RcspClient(transport, on_disconnect=lambda reason: (reasons.append(reason), disconnected.set()))
        client.start()
        transport.drop()
        self.assertTrue(disconnected.wait(1))
        self.assertIn("Bluetooth connection lost", reasons[0])
        client.close()

    def test_request_timeout(self) -> None:
        transport = FakeTransport()
        client = RcspClient(transport, timeout=0.05)
        client.start()
        try:
            with self.assertRaises(ProtocolTimeout):
                client.request(Opcode.GET_RUN_INFO, b"\xff" * 4)
        finally:
            client.close()

    def test_authentication_accepts_device_challenge(self) -> None:
        transport = FakeTransport()
        client = RcspClient(transport, timeout=0.5)
        client.start()
        outcome: list[str] = []
        errors: list[BaseException] = []

        def authenticate() -> None:
            try:
                outcome.append(client.authenticate())
            except BaseException as exc:
                errors.append(exc)

        worker = threading.Thread(target=authenticate)
        worker.start()
        try:
            request = transport.wait_for_frame()
            self.assertEqual(request.opcode, Opcode.AUTH_CHALLENGE)
            safer = SaferPlus()
            device_challenge = bytes(reversed(range(16)))
            transport.receive(Frame(
                MessageType.RESPONSE,
                Opcode.AUTH_CHALLENGE,
                request.sequence,
                safer.compute_challenge_response(device_challenge),
            ))
            challenge_response = transport.wait_for_frame()
            self.assertEqual(challenge_response.type, MessageType.RESPONSE)
            self.assertEqual(challenge_response.opcode, Opcode.AUTH_CHALLENGE)
            device_answer = safer.compute_challenge_response(device_challenge)
            self.assertEqual(
                challenge_response.payload[-16:],
                safer.compute_challenge_response(device_answer),
            )
            confirm_request = transport.wait_for_frame()
            self.assertEqual(confirm_request.opcode, Opcode.AUTH_CONFIRM)
            transport.receive(Frame(
                MessageType.EARBUDS_REQUEST,
                Opcode.AUTH_CONFIRM,
                confirm_request.sequence,
                b"\x01",
            ))
            confirm_response = transport.wait_for_frame()
            self.assertEqual(confirm_response.type, MessageType.RESPONSE)
            self.assertEqual(confirm_response.opcode, Opcode.AUTH_CONFIRM)
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(outcome, ["earbuds"])
        finally:
            client.close()
            worker.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
