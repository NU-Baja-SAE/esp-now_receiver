# ESP-NOW Receiver — Serial Data Format

The receiver prints one line per CAN message to the serial port (115200 baud, `\n` terminated):

```
KEY=VALUE
```

`KEY` is the channel name (uppercase). `VALUE` is a decimal number. Lines that do not match this format (e.g. startup messages like `[espnow] listening...`) are ignored by the plotter.

---

## Channels

| Key | CAN ID | Type | Unit / Notes |
|---|---|---|---|
| `ENGINE_RPM` | `0x441` | float | Engine RPM |
| `SECONDARY_RPM` | `0x442` | float | Secondary (driven) shaft RPM |
| `MODE` | `0x443` | int32 | eCVT operating mode (integer code) |
| `STATUS` | `0x444` | int32 | eCVT status flags (integer bitmask) |
| `TEMPERATURE` | `0x445` | float | Temperature (°C) |
| `FUEL_LEVEL` | `0x222` | float | Fuel level |
| `LINEAR_SPEED` | `0x221` | float | Vehicle speed (mph) |
| `BRAKE_POT` | `0x141` | float | Brake potentiometer position |
| `FRONT_WHEELS` | `0x142` | float | Front wheel speed |
| `MOTOR_SETPOINT` | `0x446` | int32 | Motor setpoint command |

### CAN ID scheme

Bits `[10:8]` — sender: `100` = eCVT, `010` = DAQ, `001` = HUD  
Bits `[7:5]`  — receiver mask (multiple receivers allowed)  
Bits `[4:0]`  — message ID (0–31)

---

## Legacy alias

Old firmware printed `speed_mph` instead of `LINEAR_SPEED`. The plotter remaps this automatically.

---

## Example serial output

```
ENGINE_RPM=3450.00
SECONDARY_RPM=1187.50
LINEAR_SPEED=22.40
TEMPERATURE=91.30
MODE=2
STATUS=1
```
