import os
import time
import numpy as np
import metavision_hal as hal
from metavision_sdk_core import BaseFrameGenerationAlgorithm
os.environ['MV_HAL_PLUGIN_PATH'] += '/sample'
device = hal.DeviceDiscovery.open('SampleIntegratorName:hal_toy_sample_plugin:000000')
assert device is not None
batches = []
device.get_i_event_cd_decoder().add_event_buffer_callback(lambda events: batches.append(events.copy()))
stream = device.get_i_events_stream()
decoder = device.get_i_events_stream_decoder()
stream.start()
try:
    end = time.monotonic() + 5
    while time.monotonic() < end and not batches:
        if stream.poll_buffer() > 0:
            decoder.decode(stream.get_latest_raw_data())
        else:
            time.sleep(0.01)
finally:
    stream.stop()
assert batches and len(batches[0]) > 0
image = np.zeros((500, 600, 3), dtype=np.uint8)
BaseFrameGenerationAlgorithm.generate_frame(batches[0], image)
assert image.shape == (500, 600, 3)
print(f'Synthetic camera streaming and decoding OK: {len(batches[0])} events; frame generation OK: {image.shape}')
