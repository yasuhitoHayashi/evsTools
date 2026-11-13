"""Per-camera bias settings, validated against the connected SDK facility."""
import threading
import time


class BiasController:
    NAMES = ("bias_diff_on", "bias_diff_off")

    def __init__(self, initial_values=None):
        self.lock = threading.RLock()
        self.interface = None
        self.requested = dict(initial_values) if initial_values is not None else None

    @classmethod
    def from_config(cls, config):
        """Apply the shared startup offsets to each EVS, with independent runtime state."""
        defaults = config.get("eventCam", {}).get("bias", {})
        return cls({"bias_diff_on": defaults.get("diff_on", 20),
                    "bias_diff_off": defaults.get("diff_off", 20)})

    def bind(self, interface):
        with self.lock:
            self.interface = interface
            # None means camera defaults. Explicit zero offsets must survive reconnects.
            if interface is not None and self.requested is not None:
                self.update(**self.requested)

    def read(self):
        with self.lock:
            if self.interface is None:
                raise RuntimeError("Biasを取得できません。カメラの接続を確認してください。")
            values = dict(self.interface.get_all_biases())
            ranges = {}
            for name in self.NAMES:
                if name not in values:
                    continue
                info = self.interface.get_bias_info(name)
                ranges[name] = {"min": info.get_bias_range()[0],
                                "max": info.get_bias_range()[1],
                                "modifiable": info.is_modifiable()}
            return {"values": values, "ranges": ranges,
                    "requested": dict(self.requested) if self.requested is not None else None,
                    "source": "camera_sdk", "read_at_utc_ns": time.time_ns()}

    def update(self, bias_diff_on, bias_diff_off):
        desired = dict(zip(self.NAMES, (bias_diff_on, bias_diff_off)))
        if any(type(value) is not int for value in desired.values()):
            raise ValueError("Biasは整数で指定してください。")
        with self.lock:
            before = self.read()
            for name, value in desired.items():
                limits = before["ranges"].get(name)
                if not limits or not limits["modifiable"]:
                    raise ValueError(f"このカメラでは{name}を変更できません。")
                if not limits["min"] <= value <= limits["max"]:
                    raise ValueError(f"{name}は{limits['min']}〜{limits['max']}で指定してください。")
            try:
                for name, value in desired.items():
                    if not self.interface.set(name, value):
                        raise RuntimeError(f"カメラが{name}={value}の設定を拒否しました。")
                actual = self.read()
                if any(actual["values"][name] != value for name, value in desired.items()):
                    raise RuntimeError("Biasの読み戻し値が要求値と一致しません。")
            except Exception as exc:
                restored = True
                for name in self.NAMES:
                    try:
                        restored = bool(self.interface.set(name, before["values"][name])) and restored
                    except Exception:
                        restored = False
                try:
                    restored = all(self.interface.get(name) == before["values"][name]
                                   for name in self.NAMES) and restored
                except Exception:
                    restored = False
                suffix = "変更前の値へ戻しました。" if restored else "復元を確認できません。現在値を再取得してください。"
                raise RuntimeError(f"{exc} {suffix}") from exc
            self.requested = desired
            actual["requested"] = dict(desired)
            return actual
