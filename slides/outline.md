# Slide Outline for Presentation

## Building an AI Agent Workflow for Embedded Firmware

- Henry Silva

## Can AI Agents Help Me?

- How many of you have heard of or use autonomous AI agents?

- You may have heard that they can do the following:
  - Write Code
  - Deploy Applications
  - Do QA Testing
  - And Much More

- But can it do this for embedded hardware?
  - The agent cannot see an LED or press a button

## About Me

- My name is Henry Silva.
- I was Director of Product Development at Wavelogix, a smart infrastructure start-up, for three years.
- Now I help people bring their ideas to market at Slingshot Product Development Group.

## What We Will Learn

- Instead of telling you, I am going to show you.

- The firmware does not exist yet.
  - It has the specs, the tests, and the two boards
  - It will be writing and flashing firmware while I talk

- Keep an eye on the boards — when they blink, that is a flash or a test run

## What We Are Building Today

- A wireless doorbell — two Arduino Nano 33 IoT boards, no wire between them
- Press the button on the *ringer*, the LED on the *chime* lights for 3 seconds
- All communication over BLE
- The ringer is the battery half — its radio is **off** until you press the button
- The ringer LED indicates status: blinking = still trying, solid = chime is ringing
- One sketch, two roles, chosen by a build flag

## We Need A Harness

- But Claude Code is a harness?!
- It gives the agent a shell and a filesystem — enough for software
- Hardware needs a second one: source code → flashed board → observed behavior
- Our harness closes that loop in one command:
  - compile both roles → flash both boards → run the tests → exit code
- `python3 run_tests.py` is how the agent interacts with the boards

## The Tools for the Agent

- We need two abilities: program boards and observe output
- **Program:** `arduino-cli`, boards pinned by USB serial number — not COM port
- **Observe:** USB serial, but a *protocol* instead of a log
  - `EVT name=CHIME_ON t=5210` — machine-readable, still human-readable
  - Commands back the other way: `PRESS`, `RESET`, `STATUS`
- Use AI to make this! The harness is ~500 lines and I did not write any of it.

## Specs and Tests

- Spec documents create requirements for the Agent and the tests check the requirements.
- Three specs, three questions:
  - `HARDWARE.md` — what is wired where, and which way is "on"
  - `DESIGN.md` — what the firmware must do
  - `PROTOCOL.md` — what the firmware must say for debugging
- The rule that makes LEDs testable: the event is emitted by the function that drives the pin
- The specs also list what the tests *cannot* check
- Use AI to make this! But read it to make sure it is correct.

## Using the Agent

- Give it the specs, one command, and the hardware. Then get out of the way.
- The tests are the specification — the agent does not get to edit them (hopefully)
- Let it run: edit → flash → fail → read transcript → edit again

- Let's see the results!
