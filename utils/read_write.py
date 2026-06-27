"""Pi-side I2C control for the Rpi_LedController board.

The board's firmware (TLC5940 + ATmega328P) listens on I2C as a slave at
address 0x04 (or 0x03 / 0x05 for left / right variants — set in the Arduino
sketch via SLAVE_ADDRESS). The protocol per write is a 3-byte sequence:

    [index][pwm_low][pwm_high]

where:
    - index 0..15  → set channel <index> to a 12-bit PWM value (0..4095);
                    pwm_low + (pwm_high << 8) is the little-endian 16-bit value
                    (only the lower 12 bits are used by TLC5940)
    - index 16     → clear all channels (PWM bytes are ignored, but the
                    firmware needs all 3 bytes to enter its processing branch)
    - index 0xFE   → next read returns the firmware version
    - index 0xFF   → next read returns the firmware identification

Read flow: send [index] then read 2 bytes (little-endian word back).

This replaces the previous read_write.py, which targeted addresses 0x08/0x09
and sent a 24-byte block the firmware silently truncated to 3 bytes. With
that older code only channel 0 of the LED board ever updated.
"""
import smbus
import time

# ---- configure here ----
# Slave addresses to talk to. Sketch defines: 0x03=left, 0x04=middle, 0x05=right.
# Add the addresses of the boards you actually have populated in the rig.
LED_BOARD_ADDRESSES = [0x04]

I2C_BUS = 1                     # /dev/i2c-1 on the Pi
NUM_CHANNELS = 16               # TLC5940 has 16 channels
PWM_MAX = 4095                  # TLC5940 is 12-bit
INTER_WRITE_DELAY_S = 0.005     # small gap between writes so the slave can keep up
WRITE_RETRIES = 3               # retry a dropped I2C write (transient Errno 5)
RETRY_DELAY_S = 0.003           # wait before retrying a failed write

# Special index codes (must match the sketch)
INDEX_CLEAR_ALL = 16
INDEX_VERSION = 0xFE
INDEX_IDENTIFICATION = 0xFF

# Lazy-initialised bus handle so we don't open it until first use
_bus = None


def _get_bus():
    global _bus
    if _bus is None:
        _bus = smbus.SMBus(I2C_BUS)
    return _bus


def _clamp_pwm(pwm):
    return max(0, min(int(pwm), PWM_MAX))


# ---------------------------------------------------------------------------
# Per-board, per-channel primitives
# ---------------------------------------------------------------------------

def set_channel(addr, channel, pwm):
    """Set one channel on one board to a PWM value (0..PWM_MAX)."""
    if not (0 <= channel < NUM_CHANNELS):
        raise ValueError(f"channel must be 0..{NUM_CHANNELS - 1}, got {channel}")
    pwm = _clamp_pwm(pwm)
    payload = [pwm & 0xFF, (pwm >> 8) & 0xFF]
    # write_i2c_block_data sends [command, data[0], data[1], ...] →
    # in our case [channel, pwm_low, pwm_high] which the firmware reads as
    # index + little-endian word. Retry on transient bus errors (Errno 5) so a
    # dropped write doesn't silently leave a channel unset (which corrupts the
    # LED feedback / capture illumination).
    last_err = None
    for attempt in range(WRITE_RETRIES):
        try:
            _get_bus().write_i2c_block_data(addr, channel, payload)
            return
        except Exception as e:
            last_err = e
            time.sleep(RETRY_DELAY_S)
    print(f"[read_write] I2C write to 0x{addr:02X} ch{channel} failed after "
          f"{WRITE_RETRIES} tries: {last_err}")


def clear_board(addr):
    """Clear (zero) every channel on one board.

    The firmware only enters its data-processing branch when at least 3 bytes
    are received, so we send [16, 0, 0]. The PWM bytes are ignored when the
    index is 16, but they must be present to trigger the clear.
    """
    try:
        _get_bus().write_i2c_block_data(addr, INDEX_CLEAR_ALL, [0, 0])
    except Exception as e:
        print(f"[read_write] I2C clear to 0x{addr:02X} failed: {e}")


def read_word(addr, index):
    """Read a 16-bit word back from one board's register at <index>.

    Returns the value or None on I2C failure.
    """
    try:
        # read_i2c_block_data writes [index] first (which the firmware uses to
        # set its internal pointer), then reads 2 bytes back.
        data = _get_bus().read_i2c_block_data(addr, index, 2)
        return data[0] | (data[1] << 8)
    except Exception as e:
        print(f"[read_write] I2C read from 0x{addr:02X} idx 0x{index:02X} failed: {e}")
        return None


def read_version(addr):
    """Read the firmware version word (e.g., 0x0200) from one board."""
    return read_word(addr, INDEX_VERSION)


def read_id(addr):
    """Read the firmware identification word (e.g., 0x434C = 'CL') from one board."""
    return read_word(addr, INDEX_IDENTIFICATION)


# ---------------------------------------------------------------------------
# Backwards-compatible API used by capture_framework, settings_frame, etc.
# ---------------------------------------------------------------------------

def send_to_arduino(pwm):
    """Set every channel on every configured board to the same PWM value.

    Drop-in replacement for the previous send_to_arduino(pwm) — same call shape
    used by GUI/settings_frame.py and utils/capture_framework_old.py — but now
    targets the right address(es) and uses the 3-byte-per-channel protocol the
    firmware expects (so all 16 channels actually update, not just channel 0).
    """
    pwm = _clamp_pwm(pwm)
    for addr in LED_BOARD_ADDRESSES:
        for ch in range(NUM_CHANNELS):
            set_channel(addr, ch, pwm)
            time.sleep(INTER_WRITE_DELAY_S)


def turn_off_leds():
    """Convenience: clear every configured board (sets all channels to 0)."""
    for addr in LED_BOARD_ADDRESSES:
        clear_board(addr)


# ---------------------------------------------------------------------------
# Standalone smoke test:  python3 utils/read_write.py
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("[read_write] LED board smoke test")
    for addr in LED_BOARD_ADDRESSES:
        v = read_version(addr)
        i = read_id(addr)
        if v is not None and i is not None:
            print(f"  0x{addr:02X}  version=0x{v:04X}  id=0x{i:04X}")
        else:
            print(f"  0x{addr:02X}  (read failed — is the board powered and on the bus?)")

    for level in (500, 1500, 2500, 3500, 4095):
        print(f"  ramping all channels to {level}")
        send_to_arduino(level)
        time.sleep(0.4)

    time.sleep(1)
    print("  turning off")
    turn_off_leds()
    print("[read_write] done")
