# ToolConfig

A tool-changer page that sits next to Mainsail, plus Klipper macros that make
tool-change failures recoverable. Works with
[klipper-toolchanger-easy](https://github.com/jwellman80/klipper-toolchanger-easy)
and with the regular [klipper-toolchanger](https://github.com/viesturz/klipper-toolchanger)
(see [Compatibility](#compatibility)). Built on a Voron 2.4 StealthChanger with
per-tool OptoTap probes, but nothing is specific to one printer.

Open it at `http://<printer>/toolconfig/`, or from **ToolConfig** in Mainsail's sidebar.

## Compatibility

| | klipper-toolchanger-easy | klipper-toolchanger (viesturz) |
|---|---|---|
| Web page, tool editor, dock test & align, slicer check | Yes | Yes |
| Safe failures, test mode, recovery commands | Yes | Yes |
| Live "on gantry / in dock" sensor states | Per-tool probes | Per-tool probes (`[tool_probe_endstop]` setup) or `detection_pin` |
| Failed-pickup detection | `VERIFY_TOOL_DETECTED` + probes | `VERIFY_TOOL_DETECTED`, needs `detection_pin` on every tool |
| `M112` on a failed pickup replaced | Yes (easy's `_STOP_IF_INCORRECT_TOOL`) | Not needed: upstream never runs `M112` |
| Install script adds the `[include]` | Yes | Prints where to add it |
| Tested on real hardware | Yes | Checked against the code (upstream `94756df`, April 2026), not run on a printer yet |

How it copes with the differences:
- **Tool sensors.** easy's probes carry `tool`, upstream's carry `tool_number`.
  Upstream can also own the probes inside `[toolchanger]` (`tool_probe:` in each
  `[tool]`), with no `[tool_probe_endstop]` object and no
  `DETECT_ACTIVE_TOOL_PROBE` command. `toolchanger_ui.py` reads whichever setup
  is there and publishes one view (`printer.toolchanger_ui.probes`,
  `detected_tool`, `sensors`). `TC_DETECT` reads the sensors on any setup.
- **Crash handling.** The tool-drop `crash_gcode` is set from Python rather
  than a `[tool_probe_endstop]` section, which would clash with upstream's
  toolchanger-owned probes. Upstream doesn't do tool-drop crash detection in
  that setup yet.
- **RESUME** runs Mainsail's resume when `mainsail.cfg` is included, otherwise
  plain `RESUME_BASE`.
- **Upstream and Klipper versions.** Upstream's `tool_probe.py` (as of
  `94756df`) calls Klipper's probe helpers with the older signatures. On
  Klipper v0.13.0-816 (October 2026) those take different arguments, so
  upstream's per-tool probes need a Klipper version upstream supports.
  klipper-toolchanger-easy already tracks the newer API. This is between
  upstream and Klipper; ToolConfig doesn't change it.
- **Printers without tool sensors** still get everything except the sensor
  views; the "is there a tool on the gantry?" check before homing is skipped.

Easy's own macros that ToolConfig replaces (`_STOP_IF_INCORRECT_TOOL`,
`_INITIALIZE_FROM_DETECTED_TOOL_IMPL`) are simply unused on upstream.

## What it does

**Safe failures (Klipper side, `klipper/toolchanger-safety.cfg`)**
- A failed pickup no longer runs `M112`. The stock `_STOP_IF_INCORRECT_TOOL`
  emergency-stopped Klipper, which forced a restart, re-home and QGL (and its
  `T in params` check never ran). Now the toolchanger goes into its error state,
  the carriage backs out of the dock along the dock path, the printer **stays
  homed**, and a print is paused instead of killed.
- Tool-drop crash detection no longer runs `M84` (homing is kept; hotends are
  turned off and the print pauses).
- An empty carriage is allowed (`require_tool_present: False`), so
  `TC_RETRY_PICKUP T=n` can recover without a restart.
- Probe heat is turned back off. easy's `_TAP_PROBE_ACTIVATE` heats the nozzle
  to 150 °C before each Tap probe and leaves it on, so outside a print a tool
  stayed hot until the 30-minute idle timeout (and could be docked hot). Now
  heat that only probing turned on goes off 2 minutes after homing/QGL finish
  (`probe_heat_off_delay` under `[toolchanger_ui]`). Never during a print, and
  a temperature you set yourself is left alone.
- `RESUME` re-detects the tool, then runs Mainsail's normal resume. The stock
  toolchanger `RESUME` skipped Mainsail's un-retract and temperature restore.
- Z is not trusted after a failed tool change or a crash. A pickup that jams
  in its dock can stall the gantry so the Z motors skip, while the printer
  still counts as homed; printing on then pushes the nozzle into the bed.
  `RESUME` refuses until Z is homed again or `TC_REHOME_Z` has re-set it:
  with the tool on the gantry it pulls straight back from the docks, moves
  to the dead centre of the bed (like the other Z tests), probes, corrects Z
  using that tool's probe `z_offset` and the bed mesh, and probes again to
  confirm (within 0.05 mm). It never moves in front of the docks' safe Y,
  and refuses during a print if a labelled object covers the centre. It only
  works with a tool whose probe `z_offset` was measured (Z offsets tab).
- After any G-code error klipper-toolchanger forgets which tool is on (it
  shows as "not initialized"). The tool on the gantry is now selected again
  automatically (no motion, not during prints), and the page shows the error
  with a hint.
- `TOOL_ALIGN_*` fixed: works with docks at Y > 0, enters docking mode, uses
  real toolhead coordinates, leaves the dock along the pickup path before testing.

| Command | |
|---|---|
| `TC_RECOVER` | Re-detect the tool on the carriage and clear the error (no motion) |
| `TC_RETRY_PICKUP T=n` | Recover, then pick up tool n |
| `TC_BACK_OUT T=n` | Leave tool n's dock the way a dropoff does (only moves if inside it) |
| `TC_TEST_MODE ENABLE=1 [SPEED=0.35]` | Slow dock moves; failures report-only |
| `TC_TEST_DOCK T=n CYCLES=k` | Dock/pick up tool n k times, verifying each pickup |
| `TC_CLEAR_ACTIVE_TOOL` | Forget the active tool without moving (Python helper) |
| `TC_MEASURE_Z [TOOLS=0,1] [REF=0] [X= Y=]` | Probe one bed spot with each tool's own probe and propose its Z offsets (see below) |
| `TC_SET_Z_OFFSET T=n [PROBE_Z=] [GCODE_Z=]` | Apply a tool's probe `z_offset` / `gcode_z_offset` now, until restart |
| `TC_CHECK_Z T=n [X= Y=]` | Home Z with tool n, then probe with T0: shows how far apart their Z zeros are |
| `TC_REHOME_Z [X= Y=]` | Re-set Z with the tool on the gantry by probing the bed centre (after a failed tool change) |
| `TC_Z_SUSPECT MSG= [CLEAR=1]` | Mark Z as untrustworthy until it is homed or re-set (the failure handlers do this) |
| `Z_OFFSET_APPLY_PROBE` | Mainsail's Z offset **Save**: now saves the adjustment to the tool that is on (see below) |

**Web page (`web/`)**
- **Tools**: every tool with dock position, offsets, nozzle, probe offset,
  input shaper, CAN/USB board and firmware, live temps, and sanity warnings
  (e.g. dock positions outside the axis range). A tool whose dock was never
  taught (blank, 0/0/0 or -1/-1/-1) only offers **Find dock**. While Klipper
  is down (a config error, a board it can't reach) the tools are read from
  the config files, so they can still be seen and edited.
- **Activity**: while homing, levelling or heating, the "Get the printer
  ready" box shows what is running and for how long, heaters on their way to
  temperature, the latest console message and the toolhead position.
- **Edit a tool's whole config**: a **Visual editor**
  with a card per section (board, extruder, driver, fans, LEDs, tool, probe,
  accelerometer, macro; unknown keys too) and a **Code editor** with the raw
  `Tn.cfg`. Both edit the same text. Save shows the changes, backs the file up,
  applies dock position / offsets / shaper / pressure advance / rotation
  distance live, and flags anything that needs a restart.
- **Add a tool**: copies an existing tool's file and renumbers everything
  (board, extruder, fans, LEDs, macro, probe, accelerometer), sets the CAN UUID
  (scan) or USB serial, nozzle, thermistor, max temp, and leaves the dock
  position invalid until it is taught. Review it in the editor before creating.
- **Undo**: if Klipper won't start after a change, **Undo the last ToolConfig change**
  restores the previous files and restarts.
- **Quick edits**: change any of those. Values are written to the file Klipper reads
  them from (following `[include]` order), comments are kept, a backup goes to
  `config/toolconfig-backups/`, and the value is applied live where Klipper
  allows (dock position, offsets, pressure advance, rotation distance, shaper).
- **Dock test & align**: pre-flight checks, test mode, repeated dock cycles
  with pass/fail counters, guided alignment with a fine jog pad, save the new
  dock position without restarting.
- **Z offsets** (needs a probe on every tool, e.g. Tap/OptoTap): homes Z with
  the reference tool (T0), then picks up each tool you tick and probes the
  same bed spot twice. For each tool it proposes
  - **probe `z_offset`** = the height where that tool's probe triggered, so
    homing Z with any tool gives the same Z as homing with T0;
  - **`gcode_z_offset`** = its trigger height minus T0's, i.e. how much longer
    or shorter the nozzle is. This assumes the probes press in about the same
    amount before they trigger; fine-tune with the first layer.

  **Apply and save** writes `[tool_probe Tn] z_offset` and `[tool Tn]
  gcode_z_offset` to the tool's file (backed up) and applies them live, with
  no restart. T0 keeps its own values: it defines Z. A value for the same key
  in printer.cfg's SAVE_CONFIG block would win over the file, so the page
  refuses until it is removed there.

  **Check** (per tool) homes Z with that tool, then probes the same spot with
  T0: with matching offsets T0 triggers where it does after homing with
  itself (within 0.02 mm). It ends with Z homed by T0 again. **Revert** puts a
  tool back to its values from before the measurement.

  **Z offset adjustment (babysteps).** Mainsail's Z offset **Save** runs
  `Z_OFFSET_APPLY_PROBE`, which on a toolchanger wrote a
  `[tool_probe_endstop] z_offset` that nothing reads. ToolConfig saves it to
  the tool that is on instead, in its config file (backed up), with no
  restart and no `SAVE_CONFIG`:
  - **T0** sets Z for every tool, so every tool's probe `z_offset` moves by
    the adjustment. It takes effect at the next Z home; the adjustment stays
    applied until then (saving again only adds what changed since).
  - **Any other tool**: its `gcode_z_offset` takes the adjustment over right
    away, without moving.

  The Z offsets tab has the same **Save** button. To keep Klipper's own
  behaviour, set `save_babysteps_to_tool: False` under `[toolchanger_ui]`.
- **Slicer check**: scans a G-code file for commands this Klipper does not
  have and checks the OrcaSlicer profile embedded in it (single-nozzle
  multi-material mode, nozzle sizes per tool, extruder offsets, PRINT_START
  parameters). Also checks pasted start/tool-change G-code.
- **Filament manager** (off until you turn it on under **Settings**): records
  what's loaded in each tool and uses the tools' filament sensors. When a tool
  runs out it keeps printing until the filament in its tube (its **tube
  length** minus a **safety margin**) is used up. Then a tool with the same
  material, colour and nozzle size takes over, or the print pauses if there is
  none. A different colour is only used if you pick that tool as the backup.
  - **Tools** tab: each tool's card shows its filament sensors. Set them in
    the tool's **Edit** page, under **Filament sensors**: runout sensor
    ("None (fed directly)" for a tool with no sensor), motion sensor, tube
    length and safety margin. They're saved with the rest of the tool and
    apply right away, with no restart.
  - **Filament** tab (next to Tools): set the material, colour and brand in
    each tool, or **Clear** it. A tool with nothing set shows **Tool empty**
    when its sensor reads empty, or **No filament information provided**. The
    card says what happens if the tool runs out: which tool takes over, or
    that the print pauses and why (for example, the matching tool is empty).
  - **Settings**: turn it on or off, the margin for all tools, and what to do
    on a runout or jam.
  - **Slicer check** also compares a file's filaments with what's loaded, lets
    you print them with other tools, and exports OrcaSlicer presets. The same
    check runs before every print (can be turned off).
  - **Jams**: give a tool a filament motion sensor too. If it stops while the
    runout sensor still sees filament (for `jam_confirm_length`, default
    10 mm, more extrusion) the print pauses, or only warns. After a runout
    the motion sensor is ignored until the tool is loaded again.
  - **Bypass filament sensor** (Filament tab, per tool): its sensors are
    ignored, including their own `runout_gcode`; nothing pauses for it.
  - Each tool can have its own safety margin; blank uses the global one.
  - Sensors commented out in your config files are listed greyed, with the
    file and line.
  - A tool with no colour set isn't colour-checked: files print with the tools
    they name. It never switches automatically on a runout (pick a backup).
  - Print temperature and nozzle type aren't recorded: the slicer's G-code
    sets the temperature.
  - While it's off, your sensors keep their own `runout_gcode`.
  - Saved in `filament_manager.json` next to `printer.cfg`. Commands:
    `FM_STATUS`, `FM_SET_SLOT`, `FM_SETTINGS`, `FM_CHECK`, `FM_MAP`,
    `FM_TEST_RUNOUT` (`SENSOR=MOTION` tries a jam).
  - **Coming from ToolSlots?** The filament manager replaces it. Remove
    `[include tool_slots.cfg]` from `printer.cfg` (it stays off while
    `[tool_slots]` is loaded); your slots are read from `tool_slots.json` the
    first time.
- **Boards & IDs**: all MCUs with CAN UUID / USB serial and firmware, and a
  scan for unassigned CAN boards and USB serial devices. Replaced a tool's
  board? Click the new board's UUID and assign it to the tool: its
  `canbus_uuid` is saved (backed up, undoable). This works while Klipper is
  down because it can't reach the old board, and the error box links here.
- **Matches Mainsail's theme**: dark/light mode, primary color, logo color,
  theme preset logo (or your `.theme/sidebar-logo.*`), read from Mainsail's
  settings in Moonraker (re-checked on focus and every minute). Status colors
  and the emergency stop stay fixed; `.theme/custom.css` is not applied (it
  targets Mainsail's own page).
- **Recovery banner** on every tab when a tool change fails: probe states,
  re-detect, back out, retry pickup, **Re-set Z**, resume (blocked until Z
  is re-set) or cancel.

## Install

On the printer, as the user Klipper runs as (often `pi`, but any user works):

```bash
git clone https://github.com/dking484/ToolConfig.git ~/ToolConfig
bash ~/ToolConfig/deploy/install-on-printer.sh
sudo systemctl restart klipper
```

The built web app is committed in `web/dist`, so the printer needs no Node.
Released versions are listed under
[Releases](https://github.com/dking484/ToolConfig/releases); to install one,
add `--branch v0.3.0` (or the version you want) to the `git clone`. Each
release also has a zip, but use the clone if you want Mainsail updates (below).

**ToolConfig shows in Mainsail's sidebar but opens a 404?** Installs from
v0.1.0 and earlier wrote `/home/pi/ToolConfig` into the web server config, so
any other user got a 404. Update the clone (`git pull`) and run
`bash ~/ToolConfig/deploy/install-on-printer.sh` again. If it then warns that
nginx can't read the folder, run the `chmod` it suggests.

With **klipper-toolchanger** (viesturz), the script prints where to add the
include instead: put `[include toolchanger/toolchanger-safety.cfg]` in
`printer.cfg` *after* your toolchanger and tool configs.

### Updates from Mainsail (Moonraker update manager)

ToolConfig isn't a Mainsail plugin. Mainsail's **Update Manager** panel (Machine
page) lists whatever Moonraker's update manager tracks, so add ToolConfig there.
In `moonraker.conf`:

```ini
[update_manager ToolConfig]
type: git_repo
path: ~/ToolConfig
origin: https://github.com/dking484/ToolConfig.git
primary_branch: main
channel: stable
managed_services: klipper
```

`channel: stable` offers only released versions (tags like `v0.1.0`). Leave it
out to get every change on `main` as soon as it is pushed (less tested).

Restart Moonraker (`sudo systemctl restart moonraker`); ToolConfig then shows up
next to Klipper and Mainsail with an **Update** button. An update brings the
clone up to date (to the newest release on `stable`) and restarts Klipper. The
web page, macros and Python module are served or linked straight from
`~/ToolConfig`, so nothing else needs reinstalling. Only
update while the printer is idle, since Klipper restarts and loses homing.

- `~/ToolConfig` has to be the `git clone` from above. Moonraker flags a copied
  folder or local edits as invalid or dirty.
- Re-run `bash deploy/install-on-printer.sh` only if the release notes say so (for
  example, a change to the nginx snippet).

## Develop

```bash
cd web
npm install
npm run dev     # http://localhost:5180/toolconfig/ proxied to $PRINTER_URL (default http://voron.local)
npm test        # config editor + G-code checker unit tests
```

`deploy/deploy.sh` builds and pushes to a printer over SSH (see the header for
usage). The Moonraker client, config editor, tool model and G-code checker in
`web/src/lib/` have no Vue dependency, so they can move into a Mainsail fork later.
