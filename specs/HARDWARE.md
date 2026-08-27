# Hardware

Two **Arduino Nano 33 IoT** boards on a single breadboard, each wired with an
identical circuit: one button and one LED. The boards are physically
interchangeable — which board plays which role is decided in `boards.ini`, not
by the wiring.

| Property | Value |
| --- | --- |
| Board | Arduino Nano 33 IoT |
| MCU | SAMD21G18A (Cortex-M0+, 48 MHz) |
| Radio | u-blox NINA-W102 (BLE 4.2) |
| FQBN | `arduino:samd:nano_33_iot` |
| Core package | `arduino:samd` |
| Logic level | **3.3 V** — this board is *not* 5 V tolerant |
| Serial baud | 115200 |
| Connection | USB (native CDC serial) |

> **The NINA-W102 is running the module firmware it shipped with, which is
> older than 3.0.0.** It has not been updated, and updating it is out of scope.
> Anything on the host side that requires NINA firmware 3.0.0 or newer fails at
> initialisation here, and every command issued afterwards then times out.
> Check what a dependency expects of the module *before* you build against it:
> finding out from a failing run costs a full flash-and-test cycle.

## Pin map

| Function | Digital pin | Silkscreen | Direction | Active state | Interrupt |
| --- | --- | --- | --- | --- | --- |
| LED | `D21` | `A7` | output | **active LOW** (LOW = lit) | — |
| Button | `D17` | `A3` | input | **active HIGH** (HIGH = pressed) | **none** |

> **`D17` has no external-interrupt line.** A3 is `PA10` on this variant, which
> has no EIC channel.

### LED — D21 / A7, active low

The LED is wired from 3.3 V through a current-limiting resistor into the pin,
so the pin **sinks** the current. Driving the pin LOW completes the circuit and
lights the LED; driving it HIGH turns it off.

```
   3V3 ──┬──[ 330Ω ]──┬──▶|──┬── D21 (A7)
         │            │  LED │
      (rail)          anode  cathode
```

### Button — D17 / A3, active high with external pull-down

The button connects the pin to 3.3 V when pressed. An external pull-down
resistor holds the pin at ground when the button is open, so the pin idles LOW
and reads HIGH while pressed.

```
   3V3 ──── ─┘ ┌─ ────┬──── D17 (A3)
             button   │
                   [ 10kΩ ]   pull-down
                      │
                     GND
```

## Full breadboard circuit (per board — both are wired identically)

```
                  Arduino Nano 33 IoT
                 ┌───────────────────┐
       USB ══════╡ (host / serial)   │
                 │                   │
   3V3 ──────────┤ 3V3           A7  ├──────────┐
                 │              (D21)│          │
                 │                   │        cathode
                 │                   │         ─▶|─  LED
                 │                   │         anode
                 │                   │          │
                 │                   │       [ 330Ω ]
                 │                   │          │
                 │                   ├──────────┴──── 3V3
                 │                   │
                 │               A3  ├────────┬─────── ─┘ ┌─ ──── 3V3
                 │              (D17)│        │          button
                 │                   │    [ 10kΩ ]
   GND ──────────┤ GND               │        │
                 └───────────────────┘       GND
```

Both boards share the breadboard's 3.3 V and GND rails only if they are powered
from the same source. **If each board is powered from its own USB cable, do not
tie the 3.3 V rails together** — give each board its own rail, or share GND
only. Each board is fully self-contained; there is no signal wire between them.
All communication is over BLE.
