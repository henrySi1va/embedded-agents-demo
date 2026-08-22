# Hardware

Two **Arduino Nano 33 IoT** boards on a single breadboard, each wired with an
identical circuit: one button and one LED. The boards are physically
interchangeable — which board plays which role is decided in `boards.ini`, not
by the wiring.

| Property | Value |
| --- | --- |
| Board | Arduino Nano 33 IoT |
| MCU | SAMD21G18A (Cortex-M0+, 48 MHz) |
| Radio | u-blox NINA-W102 (BLE via the `ArduinoBLE` library) |
| FQBN | `arduino:samd:nano_33_iot` |
| Core package | `arduino:samd` |
| Logic level | **3.3 V** — this board is *not* 5 V tolerant |
| Serial baud | 115200 |
| Connection | USB (native CDC serial) |

## Pin map

> **Important:** on the Nano 33 IoT the analog pins are also digital pins
> `D14`–`D21`. The pins used here are silkscreened as **A3** and **A7**, but in
> code they are referred to by their digital numbers.

| Function | Digital pin | Silkscreen | Direction | Active state |
| --- | --- | --- | --- | --- |
| LED | `D21` | `A7` | output | **active LOW** (LOW = lit) |
| Button | `D17` | `A3` | input | **active HIGH** (HIGH = pressed) |

### LED — D21 / A7, active low

The LED is wired from 3.3 V through a current-limiting resistor into the pin,
so the pin **sinks** the current. Driving the pin LOW completes the circuit and
lights the LED; driving it HIGH turns it off.

```
   3V3 ──┬──[ 330Ω ]──┬──▶|──┬── D21 (A7)
         │            │  LED │
      (rail)          anode  cathode
```

```cpp
pinMode(LED_PIN, OUTPUT);
digitalWrite(LED_PIN, HIGH);  // off  (no current flows)
digitalWrite(LED_PIN, LOW);   // on   (pin sinks current)
```

Note the inversion: `digitalWrite(LED_PIN, LOW)` means **on**. Getting this
backwards is the single easiest mistake to make in this project, and the test
suite cannot see it — the harness observes serial output, not photons.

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

```cpp
pinMode(BUTTON_PIN, INPUT);   // NOT INPUT_PULLUP — there is an external pull-down
bool pressed = digitalRead(BUTTON_PIN) == HIGH;
```

Use `INPUT`, not `INPUT_PULLUP`. The internal pull-up would fight the external
pull-down and leave the pin floating around mid-rail.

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

## Roles

The two boards run the same sketch compiled with a different role flag:

| Role | Build flag | BLE role | Button | LED |
| --- | --- | --- | --- | --- |
| `ringer` | `-DROLE_RINGER` | central (idle until pressed: scans, connects, writes, disconnects) | the doorbell button | delivery receipt: lit for 1 s once the chime acknowledges the write |
| `chime` | `-DROLE_CHIME` | peripheral (advertises continuously, waits) | unused | the bell: lit while chiming |

Swapping which physical board is which is a two-line edit in `boards.ini`; no
rewiring is required.

## Electrical limits

- SAMD21 pins are rated for ~7 mA continuous. With a 330 Ω resistor at 3.3 V
  the LED draws roughly 4 mA — comfortably inside spec.
- Do not connect any 5 V signal to these pins.
