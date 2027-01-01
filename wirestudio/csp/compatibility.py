"""Port compatibility validation.

Walks each `kind: gpio` connection in a design, infers direction from the
library pin's kind, and emits warnings when the assigned board pin has
restrictions that conflict with the use:

- `boot_strap_output`  -- pin must be HIGH or LOW at boot, used as output
- `input_only_as_output` -- input-only pin used as output (hard error)
- `boot_strap_driven`  -- strap pin read from a part that drives the line
- `serial_console`     -- pin shared with the USB serial console
- `voltage_limit`      -- pin has a voltage cap (e.g., D1 Mini A0 max 1.0V)
- `function_unsupported` -- pin tagged no_pwm/no_i2c/no_interrupt/no_fast_gpio assigned to
                            a peripheral that depends on that capability
- `adc2_wifi_conflict`  -- analog_in landed on an `adc2`-tagged pin on a
                            classic ESP32 board; the WiFi driver claims ADC2
                            so reads return errors / stale values
- `locked_pin_invalid`  -- a component's `locked_pins[role]` points at a
                            board pin whose capabilities don't satisfy the
                            library role's required kind
- `rail_note`           -- something is powered from a rail the board file
                            says is only live under a condition (a solder
                            jumper, a diode)
- `bus_peripheral`      -- a bus whose pins no one hardware peripheral
                          reaches, on a chip that fixes pins to peripherals
- `pwm_shared`          -- PWM outputs on one channel or slice (RP2040)
- `reserved_id`         -- a bus id ESPHome reserves (uart0, spi0, ...);
                            `esphome config` refuses the render

Pure: doesn't mutate the design, doesn't render, doesn't hit the network.
Cheap enough to run on every render call.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from wirestudio.library import Library, LibraryComponent
from wirestudio.model import RESERVED_BUS_IDS, generated_bus_id


@dataclass
class CompatibilityWarning:
    severity: str   # "info" | "warn" | "error"
    code: str
    pin: str
    component_id: str
    pin_role: str
    message: str


# Library pin kinds that drive the line (output direction).
_OUTPUT_KINDS = {
    "digital_out", "i2s_dout", "uart_tx", "spi_cs",
    "spi_clk", "spi_mosi",          # the controller drives these
    "i2s_lrclk", "i2s_bclk",
}
# Library pin kinds that read the line (input direction).
_INPUT_KINDS = {
    "digital_in", "analog_in", "uart_rx", "spi_miso",
}


# Lines the MCU puts its own logic level on. `uart_rx` is the part's input.
_MCU_DRIVES = {
    "digital_out", "spi_cs", "spi_clk", "spi_mosi", "uart_rx", "i2c_sda", "i2c_scl",
    "i2s_dout", "i2s_lrclk", "i2s_bclk",
}


def _direction_for(kind: str) -> Optional[str]:
    if kind in _OUTPUT_KINDS:
        return "out"
    if kind in _INPUT_KINDS:
        return "in"
    return None  # power, ground, i2c (bidi handled at the bus layer), etc.


def check_pin_compatibility(design: dict, library: Library) -> list[CompatibilityWarning]:
    out: list[CompatibilityWarning] = [
        CompatibilityWarning(
            severity="error", code="reserved_id", pin="", component_id=str(b["id"]),
            pin_role="id",
            message=f"Bus id '{b['id']}' is reserved by ESPHome, which refuses the "
                    f"render. Rename it, e.g. to '{generated_bus_id(str(b.get('type', 'bus')), 0)}'.",
        )
        for b in design.get("buses") or [] if b.get("id") in RESERVED_BUS_IDS
    ]

    board_lib_id = (design.get("board") or {}).get("library_id")
    if not board_lib_id:
        return out
    try:
        board = library.board(board_lib_id)
    except FileNotFoundError:
        return out

    components_by_id = {c["id"]: c for c in design.get("components") or []}
    lib_components: dict[str, LibraryComponent] = {}
    for cid, c in components_by_id.items():
        try:
            lib_components[cid] = library.component(c["library_id"])
        except FileNotFoundError:
            continue

    for conn in design.get("connections") or []:
        target = conn.get("target") or {}
        if target.get("kind") != "gpio":
            continue
        pin_name = target.get("pin")
        if not pin_name:
            continue  # unbound; the pin solver handles that path

        comp = components_by_id.get(conn.get("component_id"))
        lib_comp = lib_components.get(comp["id"]) if comp else None
        if not comp or not lib_comp:
            continue
        lib_pin = next(
            (p for p in lib_comp.electrical.pins if p.role == conn["pin_role"]),
            None,
        )
        if not lib_pin:
            continue

        caps = set(board.gpio_capabilities.get(pin_name, []))
        if not caps:
            continue  # unknown pin; the schema validator catches that
        direction = _direction_for(lib_pin.kind)
        component_id = comp["id"]
        pin_role = lib_pin.role

        # 1. Input-only pin used as output is a hard error.
        if direction == "out" and "input_only" in caps:
            out.append(CompatibilityWarning(
                severity="error",
                code="input_only_as_output",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} is input-only and cannot drive an output. "
                    f"{component_id}.{pin_role} ({lib_pin.kind}) needs an output. "
                    f"Pick a different pin."
                ),
            ))

        # 2. Boot strap pin used as output -- warn.
        if direction == "out":
            if "boot_high" in caps:
                out.append(CompatibilityWarning(
                    severity="warn",
                    code="boot_strap_output",
                    pin=pin_name,
                    component_id=component_id,
                    pin_role=pin_role,
                    message=(
                        f"{pin_name} must be HIGH at boot. Driving it as an output "
                        f"({component_id}.{pin_role}) is risky -- if the line is "
                        f"LOW or floating during the bootloader phase, the chip "
                        f"won't boot. Acceptable when the wired component leaves "
                        f"this pin pulled HIGH at boot (e.g., a CS line that's "
                        f"inactive-HIGH); otherwise pick a non-strap pin."
                    ),
                ))
            elif "boot_low" in caps:
                out.append(CompatibilityWarning(
                    severity="warn",
                    code="boot_strap_output",
                    pin=pin_name,
                    component_id=component_id,
                    pin_role=pin_role,
                    message=(
                        f"{pin_name} must be LOW at boot. Driving it as an output "
                        f"({component_id}.{pin_role}) is risky -- if the line is "
                        f"HIGH during the bootloader phase, the chip may enter "
                        f"the wrong boot mode (download mode, 1.8V flash voltage, "
                        f"etc.). Pick a non-strap pin if you can."
                    ),
                ))

        # 2b. A part that drives the line sets the strap at power-up. A
        # switch or open-drain line does not, so plain inputs stay silent.
        if direction == "in" and lib_pin.driven and ("boot_high" in caps or "boot_low" in caps):
            level = "HIGH" if "boot_high" in caps else "LOW"
            out.append(CompatibilityWarning(
                severity="warn",
                code="boot_strap_driven",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} must be {level} at boot, and {component_id}.{pin_role} "
                    f"drives it. If that output is not {level} at power-up the chip "
                    f"will not boot normally. Pick a non-strap pin unless the part's "
                    f"output is known to rest {level}."
                ),
            ))

        # 3. Serial console pin used at all.
        if "serial_tx" in caps or "serial_rx" in caps:
            tx_or_rx = "TX" if "serial_tx" in caps else "RX"
            out.append(CompatibilityWarning(
                severity="warn",
                code="serial_console",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} is shared with the serial console ({tx_or_rx}). "
                    f"Connecting {component_id}.{pin_role} here conflicts with USB "
                    f"flashing/logging and can corrupt boot output. Acceptable on "
                    f"deployed devices that don't use the USB UART; otherwise "
                    f"pick a different pin."
                ),
            ))

        # 4. ADC voltage limit (informational).
        if direction == "in" and "adc_no_divider" in caps and lib_pin.kind == "analog_in":
            out.append(CompatibilityWarning(
                severity="warn",
                code="voltage_limit",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} goes straight to the chip's ADC, which takes 1.0V at "
                    f"most, and this board has no divider. Add one that keeps "
                    f"{component_id}.{pin_role} under 1.0V, or a 3.3V signal can damage the chip."
                ),
            ))
        elif direction == "in" and "adc_max_1v" in caps and lib_pin.kind == "analog_in":
            out.append(CompatibilityWarning(
                severity="info",
                code="voltage_limit",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} has a 1.0V max input ceiling (after the board's "
                    f"onboard divider mapping 3.3V -> 1.0V). Verify your sensor's "
                    f"output stays within range or readings will saturate."
                ),
            ))

        # 4b. ADC2/WiFi conflict (classic ESP32 only). The WiFi driver claims
        # ADC2 at runtime; reads on these pins return ESP_ERR_TIMEOUT under
        # IDF or undefined values under Arduino while WiFi is up. ESPHome
        # always brings WiFi up, so this is effectively a hard restriction.
        if (
            direction == "in"
            and lib_pin.kind == "analog_in"
            and "adc2" in caps
            and getattr(board, "chip_variant", None) == "esp32"
        ):
            out.append(CompatibilityWarning(
                severity="warn",
                code="adc2_wifi_conflict",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} is on ADC2, which the ESP32's WiFi driver "
                    f"claims at runtime. Analog reads on this pin will fail "
                    f"or return stale values while WiFi is up. Move "
                    f"{component_id}.{pin_role} to an ADC1 pin "
                    f"(GPIO32-39 on classic ESP32)."
                ),
            ))

        # 5. Functional restrictions on the pin itself: a PWM output or an
        # interrupt-driven input landed on a pin that physically can't do it
        # (ESP8266 GPIO16 has neither timer PWM nor edge interrupts). The
        # library pin declares the need via requires_pwm / requires_interrupt;
        # the pin solver already excludes these for auto-assignment, so this
        # catches hand-bound / locked designs. Finer bus checks (a no_i2c pin
        # carrying an I2C bus) live at the bus layer below.
        if getattr(lib_pin, "requires_pwm", False) and "no_pwm" in caps:
            out.append(CompatibilityWarning(
                severity="error",
                code="function_unsupported",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} has no timer PWM. {component_id}.{pin_role} "
                    f"drives a PWM output and won't work here. Pick a "
                    f"PWM-capable pin."
                ),
            ))
        if getattr(lib_pin, "requires_interrupt", False) and "no_interrupt" in caps:
            out.append(CompatibilityWarning(
                severity="error",
                code="function_unsupported",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} can't fire edge interrupts. "
                    f"{component_id}.{pin_role} is an interrupt-driven input "
                    f"(pulse counter) and won't register here. Pick an "
                    f"interrupt-capable pin."
                ),
            ))
        if getattr(lib_pin, "requires_fast_gpio", False) and "no_fast_gpio" in caps:
            out.append(CompatibilityWarning(
                severity="error",
                code="function_unsupported",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} is outside the GPIO register block. "
                    f"{component_id}.{pin_role} is a bit-banged LED data line "
                    f"and esphome config refuses it here. Pick GPIO0-15."
                ),
            ))
        params = components_by_id[component_id].get("params") or {}
        if lib_pin.requires_pull_up and "no_pull_internal" in caps and params.get("pull_up", True):
            out.append(CompatibilityWarning(
                severity="error",
                code="function_unsupported",
                pin=pin_name,
                component_id=component_id,
                pin_role=pin_role,
                message=(
                    f"{pin_name} has no internal pull-up, which {component_id}.{pin_role} "
                    f"turns on, so esphome config refuses it here. Pick another pin."
                ),
            ))

    # 6. Bus-level pin checks. The pins assigned to a bus's clk/mosi/tx/lrclk
    # are driven by the MCU as outputs and need the same boot-strap and
    # input-only treatment as direct gpio outputs. Plus the i2c-specific
    # capability (no_i2c) and serial-console pins.
    out.extend(_bus_pin_warnings(design, board))
    out.extend(_bus_peripheral_warnings(design, board))
    out.extend(_pwm_slice_warnings(design, components_by_id, lib_components, board))

    # 7. locked_pins capability validation. A user-locked pin should
    # actually be able to play the role's library kind (analog_in lock
    # on a non-ADC pin is a mistake worth surfacing).
    out.extend(_locked_pin_warnings(components_by_id, lib_components, board))

    # 8. Rails that are only live under a condition the board file notes.
    noted = {r.name: r.note for r in board.rails if r.note}
    for conn in design.get("connections") or []:
        target = conn.get("target") or {}
        note = noted.pop(target.get("rail"), None) if target.get("kind") == "rail" else None
        if note:
            out.append(CompatibilityWarning(
                severity="warn", code="rail_note", pin=target["rail"],
                component_id=str(conn.get("component_id")), pin_role=str(conn.get("pin_role")),
                message=f"{target['rail']} rail on {board.name}: {note}",
            ))

    # 9. RMT memory. A classic ESP32 has 512 RMT symbols and ESPHome gives
    # each remote_receiver 192 by default, so a third one fails at boot.
    if board.chip_variant == "esp32":
        receivers = [c for c in design.get("components") or []
                     if c.get("library_id") == "remote_receiver"
                     and "rmt_symbols" not in (c.get("params") or {})]
        if len(receivers) > 2:
            out.append(CompatibilityWarning(
                severity="warn", code="rmt_memory", pin="",
                component_id=str(receivers[2]["id"]), pin_role="",
                message=(
                    f"{len(receivers)} remote_receivers on a classic ESP32: each takes 192 "
                    "of its 512 RMT symbols by default, so the third fails at boot "
                    "(out of RMT symbol memory). Set rmt_symbols lower (e.g. 128) on "
                    "each, or use two."
                ),
            ))

    # 10. A board whose GPIOs swing above what a part's inputs take.
    flagged: set[str] = set()
    for conn in design.get("connections") or []:
        cid = conn.get("component_id")
        lib_comp = lib_components.get(cid)
        if lib_comp is None or cid in flagged or (conn.get("target") or {}).get("kind") not in ("gpio", "bus"):
            continue
        elec = lib_comp.electrical
        limit = elec.input_max_v or elec.vcc_max
        kind = next((p.kind for p in elec.pins if p.role == conn["pin_role"]), None)
        if limit and limit < board.logic_voltage - 0.2 and kind in _MCU_DRIVES:
            flagged.add(cid)
            out.append(CompatibilityWarning(
                severity="warn", code="logic_level", pin=str(conn["target"].get("pin") or ""),
                component_id=str(cid), pin_role=str(conn["pin_role"]),
                message=(
                    f"{board.name} drives its pins at {board.logic_voltage:g}V and {cid}'s inputs "
                    f"take {limit:g}V at most. Put a level shifter between them, unless the "
                    f"module has one."
                ),
            ))

    return out


# Mirror of pin_solver's required-cap map. Kept local to avoid an import
# cycle and because the two modules are deliberately independent.
_LOCKED_PIN_REQUIRED_CAPS: dict[str, set[str]] = {
    "analog_in": {"adc"},
    # digital_in / digital_out / spi_cs all just need `gpio`; the lock is
    # validated against the same set the solver uses.
    "digital_in":  {"gpio"},
    "digital_out": {"gpio"},
    "spi_cs":      {"gpio"},
    "i2s_dout":    {"gpio"},
}


def _locked_pin_warnings(
    components_by_id: dict[str, dict],
    lib_components: dict[str, LibraryComponent],
    board,
) -> list[CompatibilityWarning]:
    out: list[CompatibilityWarning] = []
    for cid, comp in components_by_id.items():
        locked = comp.get("locked_pins") or {}
        if not isinstance(locked, dict) or not locked:
            continue
        lib_comp = lib_components.get(cid)
        if lib_comp is None:
            continue
        for role, pin_name in locked.items():
            lib_pin = next(
                (p for p in lib_comp.electrical.pins if p.role == role), None,
            )
            if lib_pin is None:
                # The solver already flags unknown roles; skip here.
                continue
            caps = set(board.gpio_capabilities.get(str(pin_name), []))
            if not caps:
                # Unknown pin name: solver/schema territory, not capability.
                continue
            required = _LOCKED_PIN_REQUIRED_CAPS.get(lib_pin.kind, set())
            if required and not required.issubset(caps):
                missing = ", ".join(sorted(required - caps))
                out.append(CompatibilityWarning(
                    severity="error",
                    code="locked_pin_invalid",
                    pin=str(pin_name),
                    component_id=cid,
                    pin_role=role,
                    message=(
                        f"{cid}.{role} is locked to {pin_name}, but that pin "
                        f"lacks {missing} which {lib_pin.kind} requires. "
                        f"Pick a different pin or remove the lock."
                    ),
                ))
    return out


def _bus_pin_warnings(design: dict, board) -> list[CompatibilityWarning]:
    """Run the same boot-strap / input-only / serial-console / no-i2c checks
    against the pins assigned to design.buses entries."""
    out: list[CompatibilityWarning] = []

    # role -> ("out" | "in") direction for each bus type. The MCU drives the
    # output side; serial console and no_i2c apply to any pin assigned.
    bus_roles: dict[str, dict[str, str]] = {
        "i2c":   {"sda": "io",  "scl": "out"},
        "spi":   {"clk": "out", "mosi": "out", "miso": "in", "cs": "out"},
        "uart":  {"tx": "out",  "rx": "in"},
        "i2s":   {"lrclk": "out", "bclk": "out"},
        # 1-wire is bidirectional on a single line; the master holds the
        # pull-up high and either side drops it. We tag direction "io"
        # because the boot-strap warnings on the master side still apply
        # (the host configures the pin) but input-only pins are usable
        # in slave-only configurations -- we leave that nuance for a
        # later pass and treat the pin like the i2c sda case.
        "1wire": {"pin": "io"},
    }

    for bus in design.get("buses") or []:
        bus_type = bus.get("type")
        if bus_type not in bus_roles:
            continue
        bus_id = str(bus.get("id", ""))
        for role, direction in bus_roles[bus_type].items():
            pin = bus.get(role)
            if not pin:
                continue
            caps = set(board.gpio_capabilities.get(pin, []))
            if not caps:
                continue
            role_label = role.upper()

            # i2c-specific: no_i2c-tagged pin.
            if bus_type == "i2c" and "no_i2c" in caps:
                out.append(CompatibilityWarning(
                    severity="warn",
                    code="function_unsupported",
                    pin=pin,
                    component_id=bus_id,
                    pin_role=role_label,
                    message=(
                        f"{pin} doesn't support I2C on this chip (commonly the "
                        f"GPIO16-style pin without the right input mode). The bus "
                        f"'{bus_id}' uses it as {role_label} -- the bus is unlikely "
                        f"to work."
                    ),
                ))
                continue

            # Output-side bus pin: boot strap warnings + input_only error.
            if direction == "out":
                if "input_only" in caps:
                    out.append(CompatibilityWarning(
                        severity="error",
                        code="input_only_as_output",
                        pin=pin,
                        component_id=bus_id,
                        pin_role=role_label,
                        message=(
                            f"{pin} is input-only and cannot drive an output. "
                            f"Bus '{bus_id}' uses it as {role_label}. Pick a "
                            f"different pin for this bus role."
                        ),
                    ))
                if "boot_high" in caps:
                    out.append(CompatibilityWarning(
                        severity="warn",
                        code="boot_strap_output",
                        pin=pin,
                        component_id=bus_id,
                        pin_role=role_label,
                        message=(
                            f"{pin} must be HIGH at boot. Bus '{bus_id}' drives it "
                            f"as {role_label}; if the line settles LOW during the "
                            f"bootloader phase the chip may not boot. Acceptable "
                            f"when the line is naturally HIGH at boot (e.g., a CS "
                            f"line that's inactive-HIGH); otherwise pick a "
                            f"non-strap pin."
                        ),
                    ))
                elif "boot_low" in caps:
                    out.append(CompatibilityWarning(
                        severity="warn",
                        code="boot_strap_output",
                        pin=pin,
                        component_id=bus_id,
                        pin_role=role_label,
                        message=(
                            f"{pin} must be LOW at boot. Bus '{bus_id}' drives it "
                            f"as {role_label}; if the line settles HIGH during the "
                            f"bootloader phase the chip may enter the wrong boot "
                            f"mode. Pick a non-strap pin if you can."
                        ),
                    ))

            # Any direction: serial console pin is suspicious.
            if "serial_tx" in caps or "serial_rx" in caps:
                tx_or_rx = "TX" if "serial_tx" in caps else "RX"
                out.append(CompatibilityWarning(
                    severity="warn",
                    code="serial_console",
                    pin=pin,
                    component_id=bus_id,
                    pin_role=role_label,
                    message=(
                        f"{pin} is shared with the USB serial console ({tx_or_rx}). "
                        f"Bus '{bus_id}' uses it as {role_label}; this conflicts "
                        f"with USB flashing/logging."
                    ),
                ))

    return out


def _peripherals(board, pin: str, line: str) -> set[str]:
    """Peripheral names whose `line` the pin can carry, from capability tags
    shaped `<peripheral>_<line>` (`i2c0_sda` -> `i2c0`)."""
    suffix = f"_{line}"
    return {cap.removesuffix(suffix) for cap in board.gpio_capabilities.get(pin, [])
            if cap.endswith(suffix) and cap.removesuffix(suffix)[-1:].isdigit()}


def _bus_peripheral_warnings(design: dict, board) -> list[CompatibilityWarning]:
    """Chips without a pin matrix (RP2040) route each bus line to fixed pins,
    and every pin of a bus has to reach the same peripheral. Only boards that
    tag their pins `i2c0_sda`, `uart1_tx` and so on are checked."""
    out: list[CompatibilityWarning] = []
    lines_by_type = {"i2c": ("sda", "scl"), "spi": ("clk", "mosi", "miso"), "uart": ("tx", "rx")}
    taken: dict[str, str] = {}
    for bus in design.get("buses") or []:
        bus_type = bus.get("type")
        lines = lines_by_type.get(bus_type, ())
        tagged = any(_peripherals(board, pin, line) & {f"{bus_type}0", f"{bus_type}1"}
                     for pin in board.gpio_capabilities for line in lines)
        pins = {line: bus[line] for line in lines if bus.get(line)}
        if not tagged or not pins:
            continue
        bus_id = str(bus.get("id", ""))
        shared = set.intersection(*(
            {p for p in _peripherals(board, pin, line) if p.startswith(bus_type)}
            for line, pin in pins.items()))
        free = sorted(shared - set(taken))
        if free:
            taken[free[0]] = bus_id
            continue
        wiring = ", ".join(f"{line.upper()} {pin}" for line, pin in pins.items())
        problem = (f"{sorted(shared)[0]} already carries bus '{taken[sorted(shared)[0]]}'" if shared
                   else f"no one {bus_type} peripheral reaches all of them")
        line, pin = next(iter(pins.items()))
        if bus_type == "i2c":
            severity, effect = "error", "ESPHome refuses the bus."
        else:
            severity, effect = "warn", "ESPHome drives it in software, slower and at more CPU cost."
        out.append(CompatibilityWarning(
            severity=severity, code="bus_peripheral", pin=pin, component_id=bus_id,
            pin_role=line.upper(),
            message=f"Bus '{bus_id}' is on {wiring}, but {problem}. {effect} Pick pins tagged "
                    f"for one free {bus_type} peripheral in the board's pin list."))
    return out


def _pwm_slice_warnings(
    design: dict, components_by_id: dict[str, dict],
    lib_components: dict[str, LibraryComponent], board,
) -> list[CompatibilityWarning]:
    """PWM outputs that share hardware on a chip whose pins are tagged
    `pwm<slice>_<channel>` (RP2040). One channel is one signal; the two
    channels of a slice run at one frequency. Two of the same part ask for the
    same frequency, so they may share a slice."""
    out: list[CompatibilityWarning] = []
    seen: list[tuple[str, str, str, str]] = []
    for conn in design.get("connections") or []:
        target = conn.get("target") or {}
        cid = conn.get("component_id")
        lib_comp = lib_components.get(cid)
        if target.get("kind") != "gpio" or lib_comp is None:
            continue
        role, pin = conn.get("pin_role"), target.get("pin")
        if not any(p.role == role and p.requires_pwm for p in lib_comp.electrical.pins):
            continue
        for cap in board.gpio_capabilities.get(pin, []):
            slice_, _, channel = cap.partition("_")
            if not (slice_.startswith("pwm") and slice_[3:].isdigit()):
                continue
            for other_cap, other_pin, other_id, other_role in seen:
                if other_pin == pin or other_cap.partition("_")[0] != slice_:
                    continue
                same_signal = other_cap == cap
                same_part = (components_by_id[other_id].get("library_id")
                             == components_by_id[cid].get("library_id"))
                if not same_signal and same_part:
                    continue
                effect = ("share one PWM channel, so both pins output the same signal" if same_signal
                          else "share one PWM slice, so both run at the frequency set last")
                out.append(CompatibilityWarning(
                    severity="error" if same_signal else "warn", code="pwm_shared", pin=pin,
                    component_id=cid, pin_role=role,
                    message=f"{cid}.{role} on {pin} and {other_id}.{other_role} on {other_pin} "
                            f"{effect}. Move one of them."))
            seen.append((cap, pin, cid, role))
    return out


@dataclass
class StrictBlock:
    """One issue that blocks generation when a design has `strict: true`.

    `kind` is "compatibility" (a pin/electrical warning) or "design" (a
    warning carried in design.warnings). `severity` mirrors the source
    level ("warn" | "error"); `detail` is a rendered one-liner for the
    caller's error message.
    """
    kind: str
    severity: str
    code: str
    detail: str


def strict_blockers(design: dict, library: Library) -> list[StrictBlock]:
    """Issues that block generation under strict mode.

    Strict mode flips the permissive default (CLAUDE.md: violations surface
    in warnings but don't block). It blocks on any compatibility entry of
    severity warn/error plus any design warning of level warn/error. Info
    entries never block. Pure: reads the design, never mutates it.
    """
    blockers: list[StrictBlock] = []
    for w in check_pin_compatibility(design, library):
        if w.severity in ("warn", "error"):
            blockers.append(StrictBlock(
                kind="compatibility",
                severity=w.severity,
                code=w.code,
                detail=f"{w.component_id}.{w.pin_role} ({w.pin}): {w.message}",
            ))
    for w in design.get("warnings") or []:
        level = w.get("level") if isinstance(w, dict) else getattr(w, "level", None)
        if level in ("warn", "error"):
            code = w.get("code") if isinstance(w, dict) else getattr(w, "code", "")
            text = w.get("text") if isinstance(w, dict) else getattr(w, "text", "")
            blockers.append(StrictBlock(
                kind="design", severity=level, code=code or "", detail=text or "",
            ))
    return blockers
