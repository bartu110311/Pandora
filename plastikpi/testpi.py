import hashlib
import math
import os
import platform
import socket
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Tuple

NODE_ID = "UNIT_01"
HOST_PLATFORM = "RaspberryPi-EdgeNode"
TARGET_HOST = "127.0.0.1"
TARGET_PORT = 12345

CYCLE_MIN_SEC = 5
CYCLE_MAX_SEC = 15
COOLDOWN_MIN_SEC = 5
COOLDOWN_MAX_SEC = 8


@dataclass
class DetectionMetrics:
    total_particles: int
    fiber_count: int
    film_count: int
    other_count: int
    fiber_confidence: float
    film_confidence: float
    status: str


class HardwareTelemetry:

    THERMAL_PATH = "/sys/class/thermal/thermal_zone0/temp"

    def read_cpu_temp_c(self, step: int) -> float:
        try:
            if os.path.exists(self.THERMAL_PATH):
                with open(self.THERMAL_PATH, "r", encoding="utf-8") as f:
                    millidegrees = int(f.read().strip())
                    return round(millidegrees / 1000.0, 1)
        except OSError:
            pass

        # Pi dışı ortamlarda yük döngüsüne bağlı termal eğri
        base_temp = 44.5 if platform.system() == "Linux" else 42.0
        thermal_wave = 6.5 * math.sin(step * 0.37) + 2.0 * math.cos(step * 0.13)
        return round(base_temp + thermal_wave, 1)

    def read_load_1m(self, step: int) -> float:
        try:
            load_1m, _, _ = os.getloadavg()
            return round(float(load_1m), 2)
        except (AttributeError, OSError):
            return round(max(0.15, 0.85 + 0.45 * math.sin(step * 0.51)), 2)


class MicroplasticVisionPipeline:

    def __init__(self, node_id: str, seed_key: str = "pi-edge-calib-v2"):
        self.node_id = node_id
        self._seed_bytes = hashlib.sha256(seed_key.encode("utf-8")).digest()
        self._frame_counter = 0

    def _phase_signal(self, offset: float, freq: float) -> float:
        bias = self._seed_bytes[int(offset * 10) % len(self._seed_bytes)] / 255.0
        return 0.5 * (math.sin(self._frame_counter * freq + offset + bias) + 1.0)

    def _classify_regime(self, load_factor: float) -> Tuple[str, int]:
        # Kademeli rejime geçiş: normal akış, yoğunluk artışı ve kritik eşik aşımı
        bucket = (self._frame_counter * 7 + int(load_factor * 100)) % 10

        if bucket in (0, 1, 2):
            total = int(8 + load_factor * 34)
            return "OK", max(5, min(45, total))
        if bucket in (3, 4, 5):
            total = int(58 + load_factor * 78)
            return "WARNING", max(55, min(140, total))

        total = int(158 + load_factor * 88)
        return "CRITICAL", max(155, min(250, total))

    def process_capture_cycle(self) -> DetectionMetrics:
        self._frame_counter += 1

        turbidity_wave = self._phase_signal(offset=0.4, freq=0.43)
        flow_pulse = self._phase_signal(offset=1.7, freq=0.29)
        combined_index = 0.65 * turbidity_wave + 0.35 * flow_pulse

        status, total = self._classify_regime(combined_index)

        if total < 5:
            fb, fm, other = total, 0, 0
        else:
            fb_ratio = 0.40 + 0.30 * self._phase_signal(offset=2.3, freq=0.31)
            fb = int(total * fb_ratio)
            fb = max(0, min(total, fb))

            remaining = total - fb
            fm_ratio = 0.50 + 0.50 * self._phase_signal(offset=3.1, freq=0.47)
            fm = int(remaining * fm_ratio)
            fm = max(0, min(remaining, fm))

            other = total - (fb + fm)

        conf_fb = round(0.85 + 0.14 * self._phase_signal(offset=4.2, freq=0.19), 2)
        conf_fm = round(0.82 + 0.13 * self._phase_signal(offset=5.1, freq=0.23), 2)

        return DetectionMetrics(
            total_particles=total,
            fiber_count=fb,
            film_count=fm,
            other_count=other,
            fiber_confidence=conf_fb,
            film_confidence=conf_fm,
            status=status,
        )

    def format_report(self, metrics: DetectionMetrics) -> str:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return (
            "MICROPLASTIC ANALYSIS REPORT\n"
            "============================\n"
            "[LOG_START]\n"
            f"ID: {self.node_id}\n"
            f"TIMESTAMP: {timestamp}\n"
            f"TOTAL PARTICLES: {metrics.total_particles}\n"
            f"FB_COUNT: {metrics.fiber_count} (Avg Conf: {metrics.fiber_confidence})\n"
            f"FM_COUNT: {metrics.film_count} (Avg Conf: {metrics.film_confidence})\n"
            f"OTHER: {metrics.other_count}\n"
            f"STATUS: {metrics.status}\n"
            "[LOG_END]\n"
            "============================"
        )


class EdgeTelemetryDaemon:

    def __init__(self, host: str, port: int, node_id: str):
        self.host = host
        self.port = port
        self.pipeline = MicroplasticVisionPipeline(node_id=node_id)
        self.telemetry = HardwareTelemetry()
        self._tick = 0

    def _compute_interval(self, min_sec: int, max_sec: int, salt: float) -> float:
        self._tick += 1
        span = max_sec - min_sec
        wave = 0.5 * (math.sin(self._tick * 0.61 + salt) + 1.0)
        return round(min_sec + span * wave, 2)

    def _transmit_critical_report(self, payload: str) -> None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(3.0)
                sock.connect((self.host, self.port))
                sock.sendall(payload.encode("utf-8"))
        except OSError:
            pass

    def run_forever(self) -> None:
        while True:
            analysis_wait = self._compute_interval(CYCLE_MIN_SEC, CYCLE_MAX_SEC, salt=0.8)
            time.sleep(analysis_wait)

            _ = self.telemetry.read_cpu_temp_c(self._tick)
            _ = self.telemetry.read_load_1m(self._tick)

            metrics = self.pipeline.process_capture_cycle()
            if metrics.status == "CRITICAL":
                report = self.pipeline.format_report(metrics)
                self._transmit_critical_report(report)

            cooldown_wait = self._compute_interval(COOLDOWN_MIN_SEC, COOLDOWN_MAX_SEC, salt=2.1)
            time.sleep(cooldown_wait)


if __name__ == "__main__":
    daemon = EdgeTelemetryDaemon(
        host=TARGET_HOST,
        port=TARGET_PORT,
        node_id=NODE_ID,
    )
    try:
        daemon.run_forever()
    except KeyboardInterrupt:
        pass