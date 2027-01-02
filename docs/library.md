# Library reference

[← docs index](index.md)

Every board, component and module currently shipped: 34 boards, 173
components (48 with data still missing), 15 modules. For which entries are
exercised by a bundled example, see
[library-coverage.md](library-coverage.md).

## Boards

`wirestudio/library/boards/`

Boards have a user tree too, at `LIBRARY_USER_DIR/boards/`, written
through `board_create` (MCP, the in-studio agent, `POST /library/boards`,
or *New board* in the studio's Boards tab). They list with `source: user`,
and a bundled id always wins. `board_check` cross-checks the pins, the
KiCad symbol and the enclosure, and renders the onboard peripherals to
ESPHome YAML; see [Checking a board](integration_spec.md#checking-a-board).
The board inspector offers the same *Copy as new*, *Edit YAML* and
*Delete* as a component's.

A board sold in several hardware revisions under one name lists them
under `revisions:`, each a map of the `radio:` keys that revision changes
(`"4.3": {radio: {txen: GPIO5}}`); the file's own `radio:` is what a
design gets when `board.revision` is unset, and `validate` warns then,
naming the pins that differ. The generators refuse a revision the file
does not list, and `board_check` checks every revision's pins.

A board that can sit on a protoboard carries `header_layout`: its header
rows left to right, viewed component side with the USB end up, each row's
pins from the USB end (`null` for a pad with no role, such as RST), plus
`row_spacing_mm` and the body size. `board_check` checks every pin is a
known role and, for a `Conn_02xNN_Odd_Even` symbol, that the order agrees
with `kicad.pin_map`. It warns when the spacing is not a whole number of
pitches, and lists the GPIOs that are on no header row.

- `esp32-devkitc-v4` — ESP32 DevKitC V4 (ESP32-WROOM-32, 4MB flash)
- `nodemcu-32s` — NodeMCU-32S (ESP32-WROOM-32, marks I2S-capable pins)
- `esp32-d1-mini` — ESP32 D1 Mini / MiniKit (ESP32-WROOM-32, CP2104; the inner header rows follow the D1 mini)
- `ttgo-lora32-v1` — LilyGO TTGO LoRa32 V1 (ESP32 + onboard SX1276 + onboard SSD1306)
- `ttgo-lora32-v2` — TTGO LoRa32 V2.1 (T3 v1.6.1; ESP32 + SX1276 + SSD1306, own PlatformIO key)
- `ttgo-t-beam` — LilyGO TTGO T-Beam v1.x (ESP32 + onboard SX1276 + NEO-6M GPS + AXP192 PMIC + 18650)
- `heltec-wifi-lora32-v2` — Heltec WiFi LoRa 32 V2 (ESP32 + SX1276 + onboard SSD1306; LoRaWAN join verified on hardware)
- `heltec-wifi-lora32-v3` — Heltec WiFi LoRa 32 V3 (ESP32-S3 + SX1262 + onboard SSD1306; LoRaWAN join verified on hardware)
- `heltec-wifi-lora32-v4` — Heltec WiFi LoRa 32 V4 (ESP32-S3R2 + SX1262 + GC1109/KCT8103L PA to 28dBm + onboard SSD1315)
- `esp32-c3-devkitm-1` — ESP32-C3-DevKitM-1 (single-core RISC-V, USB-Serial-JTAG, onboard WS2812)
- `esp32-c3-supermini` — ESP32-C3 SuperMini (tiny C3 breakout, onboard status LED)
- `esp32-c6-supermini` — ESP32-C6 SuperMini (WiFi 6 / Zigbee-capable C6, onboard WS2812)
- `esp32-s3-devkitc-1` — ESP32-S3-DevKitC-1 (dual-core Xtensa, native USB, onboard WS2812)
- `esp32-s3-supermini` — ESP32-S3 SuperMini (compact S3 breakout, onboard WS2812)
- `yd-esp32-23` — YD-ESP32-23 (VCC-GND YD-ESP32-S3 N8R8; S3 dev board with 8MB flash and 8MB PSRAM)
- `seeed-xiao-esp32c3` — Seeed Studio XIAO ESP32C3 (thumbnail-size C3 with Grove ecosystem)
- `esp32cam-ai-thinker` — AI-Thinker ESP32-CAM (ESP32-WROVER-B + OV2640 + microSD)
- `esp32-wrover-cam` — ESP32-WROVER-CAM (Freenove-style, OV2640 with the WROVER pinout)
- `ttgo-t-journal` — TTGO T-Journal (ESP32 + OV2640 + 0.91" SSD1306 + LiPo charger; no PSRAM, GPIO2 and GPIO4 free)
- `m5stack-atom` — M5Stack Atom Lite / Echo (ESP32-PICO-D4, 24mm cube, onboard SK6812)
- `m5stack-atom-echo` — M5Stack Atom Echo (ESP32-PICO-D4 + SK6812 + I2S mic/speaker)
- `m5stack-atom-matrix` — M5Stack Atom Matrix (ESP32-PICO-D4 + 5x5 SK6812 matrix + MPU6886 IMU + IR)
- `m5stack-atomu` — M5Stack AtomU (ESP32-PICO-D4 USB-A stick + SK6812 + PDM mic + IR)
- `m5stack-atoms3` — M5Stack AtomS3 (ESP32-S3 + onboard 0.85" 128×128 ST7789 + IMU)
- `m5stack-atoms3-lite` — M5Stack AtomS3 Lite (ESP32-S3-FN8 + WS2812 + button + IR)
- `rpi-pico-w` — Raspberry Pi Pico W (RP2040, the one non-Espressif board; see below)
- `wemos-d1-mini` — WeMos D1 Mini (ESP-12F module, ESP8266)
- `nodemcu-v2` — NodeMCU v2 (ESP-12E/F module, ESP8266, breaks out RX/TX/MISO/MOSI as D9-D12)
- `nodemcu-v3` — LoLin NodeMCU V3 (ESP8266, CH340): the same pins as v2 on a wider board, with USB's 5 V on VU
- `esp12e` — bare ESP-12E/F module on an ESP-07/12 breakout: no USB, 3.3 V in, and an ADC that stops at 1.0 V
- `esp01_1m` — ESP-01S 1MB module / Sonoff Basic-class devices
- `esp8285-1m` — Generic ESP8285 1MB SoC (Athom / Sonoff Basic R3+ / Tuya smart plugs)

The Pico W builds on ESPHome's `rp2` platform. It differs from the ESP
boards in three ways the checks know about:

- Each I2C, SPI and UART peripheral reaches fixed pins only. The board file
  tags every pin with what it reaches (`i2c0_sda`), and a bus no one
  peripheral can serve reports `bus_peripheral`.
- PWM pins share hardware in pairs. Outputs that would copy each other or
  fight over one frequency report `pwm_shared`.
- ESPHome has no RP2040 driver for the camera, I2S audio, APA102 and
  `esp32_rmt_led_strip` parts; using one reports `platform_unsupported`.
  For addressable strips use `ws2812b`.

Its first flash is a UF2 file: hold BOOTSEL while plugging in USB and copy
the file to the drive that appears. Updates then go over Wi-Fi. The
Tasmota, WLED, LoRaWAN and Meshtastic targets don't support it.

### Boards without firmware

ESPHome does not run on an AVR, so the Arduino boards are marked
`hardware_only: true`. They work for inventory, wiring, the schematic,
the PCB and the BOM. They produce no firmware, so a compile or push is
refused.

- `arduino-uno` — Arduino Uno R3 (ATmega328P)
- `arduino-nano` — Arduino Nano v3 (ATmega328P)
- `arduino-mega` — Arduino Mega 2560 R3
- `pro-micro` — SparkFun Pro Micro, the 5 V/16 MHz version (ATmega32U4)

`logic_voltage` is what a board's pins drive when high, 3.3 unless the
file says otherwise. These drive 5 V, and a part whose inputs take less
reports `logic_level`. The limit is the part's `vcc_max`, or
`electrical.input_max_v` where the datasheet gives the inputs their own.

The Uno and Mega footprints are the board plugged in face down, since
their sockets point up. To make a shield, flip the footprint to the back of
the PCB. KiCad has no Mega or through-hole XBee, so those footprints ship in
`wirestudio/library/kicad/`.

## Components

`wirestudio/library/components/`

A second tree at `LIBRARY_USER_DIR` (`/data/library` in the image) holds
components written at runtime through `component_create` (MCP, the
in-studio agent, `POST /library/components`, or the *New component*
editor in the studio's Components tab). They load like bundled ones and
carry `source: user` in listings; a bundled id always wins, so a user
file cannot shadow a shipped component. `component_check` reports what
it verified and what it never does: it is a structural gate, not a
simulator. A user component's inspector card offers *Edit YAML* and
*Delete*; a bundled one offers *Copy as new*, which opens the editor on
its source with a fresh id.

_Environmental sensors:_
- `bme280` — Bosch temperature/humidity/pressure sensor (I2C)
- `bmp180` — Bosch BMP180/BMP085 barometric pressure + temperature (I2C)
- `bmp280` — Bosch temperature/pressure sensor (I2C, no humidity)
- `dht` — DHT11 / DHT22 / AM2302 temperature + humidity (single-wire)
- `htu21d` — TE Connectivity HTU21D temperature + humidity (I2C; covers Si7021 / SHT2x)
- `sht3xd` — Sensirion SHT3x / SHT4x precision temp + humidity (I2C; modern default)
- `aht10` — Aosong AHT10 / AHT20 cheap temp + humidity (I2C; AliExpress weather modules)
- `grove-aht20` — Seeed Grove AHT20 temp + humidity (I2C; plug-in Grove module)
- `ds18b20` — Dallas DS18B20 1-Wire temperature sensor (single-pin bus + 4.7kΩ pull-up)
- `bh1750` — BH1750FVI ambient light sensor in lux (I2C; GY-30 / GY-302 modules)
- `bme680` — Bosch BME680 temperature/humidity/pressure/gas sensor (I2C)
- `sht4x` — Sensirion SHT4x temperature + humidity (I2C)
- `veml7700` — Vishay VEML7700 ambient light sensor in lux (I2C)

_Air quality:_
- `scd4x` — Sensirion SCD4x true-CO2 sensor (photoacoustic NDIR, I2C)
- `mhz19` — Winsen MH-Z19 NDIR CO2 sensor (UART)
- `sgp4x` — Sensirion SGP40 / SGP41 VOC / NOx index sensor (I2C)
- `pmsx003` — Plantower PMS5003 / PMS7003 particulate matter sensor (UART)

_Specialty sensors:_
- `max31855` — Maxim K-type thermocouple amplifier (SPI; -270..+1372°C)
- `hx711` — AVIA 24-bit load-cell ADC (custom 2-wire serial)
- `tsl2561` — AMS ambient light sensor (lux, I2C)
- `mpu6050` — InvenSense 6-axis IMU (3-axis accel + 3-axis gyro + die temp, I2C)
- `mpu6886` — InvenSense MPU6886 6-axis IMU (the onboard IMU on the M5Stack Atom / AtomS3 family, I2C)

_Presence / distance:_
- `hc-sr04` — ultrasonic distance sensor (4-pin: VCC, GND, TRIGGER, ECHO)
- `as312` — AS312 PIR motion sensor (3.3 V only; the one on the D1 mini PIR shield)
- `hc-sr501` — PIR motion sensor (used as a generic PIR)
- `rcwl-0516` — microwave doppler motion sensor (low-power PIR alternative)
- `ld2420` — Hi-Link LD2420 24GHz mmWave presence sensor (UART)
- `ld2410` — Hi-Link LD2410 24GHz mmWave presence sensor (UART)
- `vl53l0x` — STMicro VL53L0X laser time-of-flight distance (I2C; indoor up to ~1.2m)

_RFID / radios:_
- `rc522` — MFRC522 RFID reader (SPI, singleton)
- `rdm6300` — RDM6300 125kHz EM4100 RFID reader (UART, singleton)
- `pn532` — NXP PN532 NFC / RFID reader (13.56MHz, I2C)
- `wiegand` — Wiegand keypad / card reader interface (D0/D1)
- `sx127x` — Semtech SX1276/SX1278 LoRa radio (SPI, singleton)
- `cc1101` — TI CC1101 sub-GHz transceiver (SPI, singleton)
- `rf_bridge` — Sonoff RF Bridge 433MHz EFM8 module (UART, singleton)

_Displays:_
- `ssd1306` — SSD1306 / SH1106 OLED, 128×64 down to the 0.66" 64×48 (I2C)
- `st7789` — Sitronix ST7789V color TFT (SPI write-only)
- `ili9xxx` — ILI9341 / ILI9486 / ILI9488 SPI TFT
- `lcd_pcf8574` — HD44780 16x2 / 20x4 LCD via PCF8574 I2C backpack
- `lcd_gpio` — the same LCD without a backpack, on six GPIOs
- `tm1638` — TM1638 8-digit 7-segment + 8 LEDs + 8 buttons combo
- `max7219` — MAX7219 7-segment / 8x8 LED matrix driver (SPI)
- `tm1637` — TM1637 4-digit 7-segment display module

_Touch / input:_
- `xpt2046` — XPT2046 resistive touchscreen controller (SPI)
- `rotary_encoder` — Quadrature rotary encoder (KY-040 style)

_IO expanders + ADC hubs:_
- `mcp23008` — 8-bit I2C GPIO expander (Microchip)
- `mcp23017` — 16-bit I2C GPIO expander (Microchip)
- `sx1509` — 16-bit I2C GPIO expander (Semtech), 3.6 V at most
- `mcp23s17` — 16-bit SPI GPIO expander (Microchip); same pins and `mcp23xxx:` discriminator as the MCP23017, hardware address 0-7 on one CS
- `pcf8574` — NXP PCF8574 / PCF8575 8-/16-bit I2C GPIO expander (cheap, weak open-drain)
- `sn74hc595` — TI SN74HC595 8-bit shift register (output expander, daisy-chainable)
- `pca9685` — NXP PCA9685 16-channel 12-bit PWM driver (I2C)
- `ads1115` — TI 4-channel 16-bit ADC (I2C) hub; rescues ESP32 designs from the ADC2/WiFi conflict
- `ads1115_channel` — one logical reading on an ADS1115 hub (multiplexer + gain + update_interval per channel)
- `tcrt5000` — TCRT5000 / LM393 reflective sensor (HW-870): digital threshold, analog level, or both
- `qtr_8a` — Pololu QTR-8A, up to eight reflectance channels on ADC pins
- `sparkfun_line_array` — SparkFun Line Follower Array, eight digital reflectance sensors over I2C (SX1509)
- `flex_sensor` — bend sensor on a divider, as resistance and percent between two calibrated points
- `mcp3008` — Microchip 8-channel 10-bit ADC (SPI) hub; VREF pin sets full scale
- `mcp3008_channel` — one single-ended reading on an MCP3008 hub (number + reference_voltage + update_interval per channel)

_Generic IO:_
- `gpio_input` — generic binary_sensor on a GPIO or expander pin (buttons, limit switches, door/window/motion sensors)
- `gpio_output` — generic switch on a GPIO or expander pin (relays, indicators)
- `adc` — generic analog input (battery monitoring, potentiometers, LDRs)
- `pc817_board` — 8-channel optocoupler input board (HY-M158), one binary_sensor per wired channel
- `potentiometer` — analog knob / slider on an ADC pin
- `pulse_counter` — pulse counter / tachometer (RPM, flow, energy meters)

_Actuators / power:_
- `uln2003` — ULN2003 stepper driver for the 28BYJ-48 geared stepper
- `pwm_fan` — 12V 4-wire PWM fan with tachometer feedback
- `servo` — hobby servo (SG90 / MG90S class, 50Hz PWM)
- `hbridge` — two-input H-bridge DC motor driver (DRV8833 / TB6612 / relay pair); bare outputs, interlocked switches, or an hbridge fan
- `drv8871` — DRV8871 motor driver, 6.5-45 V and 3.6 A peak; the `hbridge` interface
- `l298n` — one channel of an L298N board, up to 46 V and 2 A, with its enable pin as the PWM input when wired
- `hbridge_mosfet` — the same interface as a discrete IRF4905 / IRFZ44N bridge; its `subcircuit` expands into 15 parts in the schematic, PCB and BOM
- `ims-1` — IMS-1 high-current H-bridge module (20-50 A, RPWM / LPWM / EN) as an hbridge fan capped at 98% duty, with motor current and supply voltage read through dividers
- `usb_c_power_in` — USB-C receptacle feeding the 5 V rail, with the two 5.1k CC pull-downs a C-to-C source needs and a bulk cap; power only, no ESPHome config (`r_cc` / `c_bulk` set the values)

_Building blocks (discrete subcircuits, checked like any component; each expands into its parts in the schematic, PCB, BOM and inventory check, and declares the electrical rules it is held to under `verify:`):_
- `led_indicator` — one LED and its series resistor on a GPIO (`r_led` sets the resistor)
- `npn_low_side_driver` — 2N3904 low-side switch with base resistor, pull-down and flyback diode; relay coils, buzzers, loads to ~75 mA
- `mosfet_low_side_driver` — IRLZ44N logic-level low-side switch with gate resistor, pull-down and Schottky flyback; motors, heaters, LED strips, optional PWM
- `voltage_divider` — divider plus filter cap on an ADC pin; `r_top` / `r_bottom` set the BOM values and the multiply filter together
- `level_shifter` — one BSS138 bidirectional line between 3.3 V and a 5 V device (no ESPHome config of its own)
- `level_shifter_4ch` — the ready-made board with four such lines; the far sides are nets `HV1`-`HV4` a connector can take
- `axp192` — X-Powers AXP192 PMIC (T-Beam battery/rail management; no ESPHome core component yet)

_Connectors (passthrough positions; each takes a rail or a `net` target onto another component's role or subcircuit node, and the `family` param picks the JST-XH / JST-PH / pin-header / screw-terminal footprint):_
- `connector_1x02` … `connector_1x08` — wire-to-board connectors for a harness, a breakout or a panel pigtail (`family` picks JST-XH, JST-PH, pin header or screw terminal); the schematic, PCB, BOM and CPL put each position's pad on the net it names
- `connector_2x05_idc` — shrouded 2x5 box header for a 10-way ribbon

_Light / audio / camera:_
- `ws2812b` — WS2812B / SK6812 addressable RGB LED (1-wire NeoPixel; bit-banged or ESP8266-DMA)
- `esp32_rmt_led_strip` — same WS2812 / SK6812 silicon, ESP32 RMT-driven (preferred on ESP32 / S2 / S3 / C3)
- `apa102` — APA102 / SK9822 addressable RGB strip (DotStar, SPI-style)
- `max98357a` — Maxim Class-D mono I2S amp + DAC
- `uda1334a` — stereo I2S line-out DAC (the CJMCU-1334 board); its audio outputs are nets `LOUT`, `ROUT` and `AGND` a connector can take
- `i2s_microphone` — I2S / PDM microphone (SPM1423 on the M5Stack Atom Echo / AtomU, or a standard I2S mic)
- `rtttl` — piezo buzzer + RTTTL melody player (PWM output)
- `remote_transmitter` — IR transmitter / blaster on a single GPIO (the onboard IR LED on the M5Stack Atom family)
- `rf_transmitter` — 433 / 315 MHz OOK transmitter (STX882, FS1000A), with a Home Assistant button per RC-switch code
- `remote_receiver` — IR demodulator, or a 433 MHz OOK data line, on a single GPIO
- `esp32_camera` — ESP32 OV2640 / OV7670 / OV5640 camera

_Power metering:_
- `cse7766` — Chipsea AC voltage / current / power / energy over UART 4800 8E1 (Athom v2/c3 + Sonoff plugs)
- `hlw8012` — HLW8012 / BL0937 / CSE7759 AC power meter via 3-pin pulse interface (older Athom v1 + Sonoff POW R1)
- `bl0906` — Belling 6-channel AC energy meter over UART 19200 (Athom EM6 / whole-home sub-metering)
- `pzemac` — Peacefair PZEM-004T v3 AC energy monitor (Modbus RTU over UART)
- `ct_clamp` — current transformer clamp (SCT-013 class, analog)
- `ina219` — TI INA219 high-side DC current / power monitor (I2C)
- `battery_adc` — onboard battery sense divider (the boards that route VBAT to an ADC pin)
- `modbus` + `sdm_meter` — Modbus RTU bus (RS485 via MAX485 transceiver) + Eastron SDM120/220/230/630 single/three-phase DIN-rail meter
- `enc28j60` — wired Ethernet over SPI for an ESP32; drop the Wi-Fi secrets for Ethernet alone, or keep them as the fallback
- `rs485_transceiver` — the 3.3 V UART to A/B converter under `modbus` (MAX3485, SN65HVD75); point DE at the FLOW role

_Vendor bridges:_
- `tuya` + `tuya_switch` + `tuya_sensor` — Tuya MCU UART bridge plus per-datapoint switch and sensor platforms (smart plugs / switches / climate gadgets that ship with an ESP8266-class radio talking to a separate Tuya MCU)

_Displays (HMI):_
- `nextion` — Nextion HMI smart display over UART 9600 (T/K/P series; .tft uploaded separately via Nextion Editor)

_Location:_
- `uart_gps` — generic UART GPS module (NEO-6M / NEO-8M)

The `gpio_input` / `gpio_output` components and the `kind: expander_pin`
connection target together let downstream platforms hang off any expander
without bloating `esphome_extras`. See
[`securitypanel.json`](../wirestudio/examples/securitypanel.json) for a
12-sensor MCP23017 wiring or
[`awning-control.json`](../wirestudio/examples/awning-control.json) for a
mix of expander inputs and outputs.

The library spans the device classes used across the
[`moellere/esphome`](https://github.com/moellere/esphome) device
configurations and keeps growing as new device configs land.

### Parts without a driver

ESPHome has no driver for these, so they are marked `hardware_only: true`.
They are wired and drawn on any board and are absent from its firmware:
`validate` says so with a `hardware_only` note, and the recommender leaves
them out.

- `nrf24l01` — nRF24L01+ 2.4 GHz radio (3.3 V; its inputs take 5 V)
- `nrf24l01_yl105` — the same radio on a YL-105 5 V adapter
- `xbee_s2` — Digi XBee S2 (Zigbee, UART)
- `xbee_pro_s2b` — Digi XBee-PRO S2B (Zigbee, UART, 205 mA while sending)
- `ultrasonic_3pin` — ultrasonic sensor with trigger and echo on one pin
- `sd_card_shield` — SD card slot with level shifting (Seeed)
- `usb_host_shield` — USB host (MAX3421E)
- `xbee_shield` — XBee carrier (SparkFun); supply figures missing
- `mcufriend_tft` — 2.4" parallel TFT shield; supply figures missing
- `sbus_converter` — SBUS/PPM/PWM converter; inventory only until its pinout is known

## Modules

`wirestudio/library/modules/`

A module is a named group of components with its wiring already drawn:
adding one to a design places every member and its connections in one
step. `inventory_set` takes a module's `library_id` the same way it
takes a component's.

A shield lists the boards it plugs onto under `fits:` and the pins its
copper fixes under each member's `pins:`. On those boards the pins are
inserted as pin locks, so the solver keeps them and two shields on one pin
report `gpio_conflict`; after moving a shield's solder jumper, change the
lock. On any other board the members are wired like loose parts. Roles
under `unconnected:` are never wired. A power module's `power:` block
replaces the design's supply and current budget.

- `d1-mini-battery` — LiPo charger and 5 V boost, the cell read on A0 (D1 mini shield)
- `d1-mini-button` — one button on D3 (D1 mini shield)
- `d1-mini-dc-power` — 7-24 V in, 5 V 1 A out; sets the supply only (D1 mini shield)
- `d1-mini-oled-066` — 64×48 SSD1306 (D1 mini shield)
- `d1-mini-pir` — AS312 motion sensor on D3, best moved (D1 mini shield)
- `d1-mini-rgb-led` — seven WS2812B on D4 (D1 mini shield)
- `env-display` — BME280 and a 128×64 OLED sharing one I2C bus
- `fan-controller` — panel potentiometer setting a 4-wire PWM fan, tachometer reported back
- `motion-light` — HC-SR501 PIR paired with an addressable status LED
- `oled-knob-13` — 1.3-inch SH1106 OLED, EC11 rotary encoder and two push buttons on one board
- `relay-4ch` — four independently switched relay / MOSFET outputs

The four Arduino Uno shields:

- `uno-sd-card` — SD card on SPI, CS on D4 (Seeed)
- `uno-tft-24` — MCUFRIEND 2.4" parallel TFT on D2-D9 and A0-A4
- `uno-usb-host` — MAX3421E USB host, SS on D10 and INT on D9
- `uno-xbee` — XBee carrier on D2 and D3 (SparkFun)

## Protoboards

`wirestudio/library/protoboards/`

A solderable protoboard: its outline, its hole grid, which rows each
column joins into a strip, its rails with the polarity the silkscreen
marks, and its mounting holes. Positions are millimetres from the
top-left corner, component side up, column 1 on the left. Holes are
named as the silkscreen names them: row plus column (`J16`), or rail plus
column (`TP30`). `node(hole)` gives the copper a hole is on, so two holes
connect when their nodes match. A row in no strip is a lone pad, as on
perfboard. A rail that stops short of the board's ends gives its
`first_column` and `last_column`. These are the boards the protoboard layout
([#478](https://github.com/moellere/WireStudio/issues/478)) places a
design on.

- `adafruit-perma-proto-half` — Adafruit Perma-Proto half-sized (1609): 30 columns, 5-hole strips either side of the channel, four rails
- `adafruit-perma-proto-full` — Adafruit Perma-Proto full-sized (1606): 60 columns, same layout; rail splits and mounting-hole positions not checked on a board
- `gikfun-gk1007` — Gikfun solder-able breadboard (GK1007): 30 columns, rows `a`-`j` as on its silkscreen, rails on columns 2-29, corner mounting holes; scaled from Gikfun's dimension drawing, rail polarity checked on a board

A design places itself on one in its `protoboard` block (see
[design-schema.md](design-schema.md)): the dev board by the hole under
its first `header_layout` pin and the way its USB end points, each part
by pin to hole (`bridge.q_hi_a` for a subcircuit part, the pin names its
symbol uses), and each wire by its two holes. Validate checks the result
against the netlist and reports `protoboard_*` warnings. The build sheet
is drawn to scale, so printing it at 100% gives a 1:1 template:

```
python -m wirestudio.generate.protoboard_gen design.json -o sheet.svg
```

Whatever the block does not pin is placed by the generator on every run
and never stored: the module first (each pin on a strip of its own, USB
end at a board edge; a module too wide to leave a free hole beside every
pin is wired from the solder side, in the holes under it), then each through-hole part along a row, then the
wires that join each net's strips, using a rail where that is shorter.
Wires run along a row or a column: where no straight wire reaches, the
route turns on an empty strip (two turns to cross the channel) or ends in
a hole a lead is already in, and a diagonal is the last resort. A wire never lies along another one or
passes over a mounting hole.
A part's leads go on in the order its subcircuit lists its pins, or in
pin-number order for a header; a part with neither (a chip symbol named
by function, such as the DS18B20) or with an SMD footprint is listed as
not placed. Set `auto_place: false` to check a board built by hand
without anything added.

In the Studio, the Inspector's **Protoboard** section picks the profile
and turns auto-placement on or off; **Build sheet** (also the Protoboard
button under Output) shows the sheet and the check findings, downloads
the SVG, and **Pin layout** writes the generated placement into the
design so it stays put when other parts change. Over MCP and in the
agent the same steps are `list_protoboards`, `set_protoboard`,
`protoboard_layout` and `pin_protoboard_layout`. Choosing another
profile drops what was pinned on the old one.

`tests/fixtures/protoboard/half-bridge.json` is a worked example placed by
hand: two MOSFET half-bridges and an S3 SuperMini on a half-size
Perma-Proto. `half-bridge-auto.json` is the same design with nothing
pinned.

## Promoting a community entry

Components and boards shared to the community catalogue's `library/`
are MIT, so the maintainer can bring one into the bundled library. That
is a per-entry decision, made in a pull request here:

```
python scripts/promote_library.py ../wirestudio-designs boards/<id>          # dry run
python scripts/promote_library.py ../wirestudio-designs boards/<id> --write
```

The dry run checks the entry's `meta.yaml` (a handle to credit, MIT, an
https `source`), runs the board or component gate against the bundled
library, and prints the file it would add. `--write` adds that file under
a header crediting the author, the catalogue path, the license and the
source. It also adds a CHANGELOG line naming the author, and the coverage
and framework baseline entries `coverage_matrix.py --strict` needs for a
part with no example and no framework blocks. It then lists what is left
by hand: this file's line for the part, an example if one is worth
having, and the catalogue files the next pin bump there removes. Those
are the entry and any design's copy of it, because the catalogue refuses
a bundled id.

## Sourcing

Each part of an entry has its own best source; some are mined, some are
hand-curated. Nothing is vendored: the tree carries derived data, and
[`LICENSES.md`](../LICENSES.md) names every source.

| Field | Source | Mined |
|---|---|---|
| Board `mcu`, `chip_variant`, `platformio_board`, `flash_size_mb` | PlatformIO board JSON (`platform-espressif32`, `platform-espressif8266`) | yes |
| Board GPIO capabilities (PWM, ADC, strap, input-only, bus defaults) | Espressif hardware reference and module datasheets | partly |
| Board rails, USB bridge, header order (`kicad.pin_map`), outline (`enclosure:`) | the vendor's schematic, pinout or dimension drawing, cited in the board file by repository and commit | no |
| Component ESPHome template and config shape | ESPHome's own component schema | yes |
| Component pin roles and required buses | ESPHome's integration code (`cv.GPIOSensor`, bus hooks) | partly |
| Component voltage range, current draw, pull-ups, decoupling | the datasheet | no |
| Component KiCad symbol and footprint | KiCad's libraries, through `python -m wirestudio.kicad.import` | yes |

Components follow ESPHome: every part it supports belongs here, drafted
by machine if nobody has written it up (next section). Boards cover the
ones in use. Each board file carries its own full pin table. A user component
authored in the studio goes through the same `esphome config` gate as
a library one.

## Absorbed components

`scripts/esphome_absorb.py` runs weekly against the newest ESPHome
release and opens a pull request with a draft for each part the library
lacks: everything new in the release, then parts from the backlog up to
25 in a run.

It works from the config schema ESPHome publishes, so a draft has a
template, params and pin roles, and has passed `esphome config`. The
schema has no electrical or KiCad data, and the draft says so:

```yaml
unverified: [electrical, kicad]
```

- The ESPHome YAML works as for any other part.
- `/design/validate` and the agent return a `component_unverified`
  warning: nothing checks the part's supply, current, logic level or
  pull-ups.
- With `kicad` listed, the part is left out of the schematic and the PCB.
- The library list shows a chip, and the recommender ranks the part below
  an equal match that is filled in.
- `docs/library-coverage.md` lists it apart, and it needs no example or
  framework block.

To finish one, fill the block in from the datasheet and remove its name
from `unverified:`; with the list gone the part is held to everything
else in this document. Delete the "Drafted from" sentence in `notes:` too.

Every ESPHome integration that takes a bus or a pin ends up as a
component or in `scripts/esphome_absorb.yaml`, with a reason:

- `skip:` is written by hand, for what isn't a part: the chip's own
  peripherals, ESPHome plumbing, finished products. To reject a draft,
  delete its file and add it here, or the next run drafts it again.
- `deferred:` is written by the script, for what the schema leaves open
  (an I/O expander's pin count, a required value with no default). Write
  those by hand; a template that names the integration takes it off the
  list of things to try.
