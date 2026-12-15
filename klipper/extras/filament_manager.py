# Filament manager, part of ToolConfig: what is loaded in each tool, and what
# to do when one runs out. Loaded by toolchanger_ui.py (no section of its
# own). Off until it is turned on in ToolConfig's Settings; while it is off
# nothing here acts and the filament sensors keep their own settings.
#
#  - Slots: per tool the filament (material, colour, name, temperature), the
#    nozzle type, the filament sensor and the tube length from that sensor to
#    the extruder gears. Kept in filament_manager.json next to printer.cfg;
#    changed with FM_SET_SLOT (the web page uses it too).
#  - Runout countdown: a sensor that trips still leaves the tube's worth of
#    filament to print. The tool keeps printing until it has pushed
#    tube length - margin, then its backup tool takes over, or the print
#    pauses if there is none. The backup is a tool with the same filament
#    (same material, close colour, same nozzle). Another colour is only used
#    when the user chose that tool as the backup.
#  - Jams: a tool can also have a filament motion sensor. If it stops while
#    the runout sensor still sees filament (and stays stopped for
#    jam_confirm_length more of extrusion) the filament is stuck: the print
#    pauses, or only a warning is shown. After a runout the motion sensor is
#    ignored until the tool is loaded again (the tail stops moving too).
#  - Tool map: the G-code's T1 can be printed by another tool. T<n>, M104
#    and M109 with T= are redirected while a print runs. PRINT_START and
#    PRINT_END keep the real tool numbers (they home with T0 and so on);
#    PRINT_START's TOOL= is redirected instead.
#  - Print check: before SDCARD_PRINT_FILE starts a file, the filaments the
#    slicer wrote into it (OrcaSlicer, PrusaSlicer, SuperSlicer) are compared
#    with the slots. On a mismatch Mainsail shows a prompt: use the tools
#    that match, print anyway, or cancel.
#
# Works with klipper-toolchanger (viesturz) and klipper-toolchanger-easy,
# and with plain multi-extruder printers (tool n = extruder n).
#
# This file may be distributed under the terms of the GNU GPLv3 license.

import json, logging, os, re

VERSION = '0.1.0'
SLOT_FIELDS = ('material', 'color', 'name', 'tube_length', 'backup',
               'sensor')
# Changing one of these is a new filament: the backup goes back to 'auto'
FILAMENT_FIELDS = ('material', 'color', 'name')
HEAD_BYTES = 32 * 1024
TAIL_BYTES = 320 * 1024
EVENT_LIMIT = 30
SENSOR_TYPES = ('filament_switch_sensor', 'filament_motion_sensor')


# ---------------------------------------------------------------------------
# Pure helpers (tests/test_filament_manager.py)

def norm_color(s):
    """'#ff8000', 'FF8000', '#FF8000FF' -> 'FF8000'; '' when not a colour."""
    s = (s or '').strip().lstrip('#').upper()
    if len(s) == 8:
        s = s[:6]
    if len(s) == 3:
        s = ''.join(c * 2 for c in s)
    return s if re.fullmatch(r'[0-9A-F]{6}', s) else ''


def color_distance(a, b):
    """Straight RGB distance, 0 (same) .. 441 (black vs white)."""
    a, b = norm_color(a), norm_color(b)
    if not a or not b:
        return 0.
    ca = [int(a[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return sum((x - y) ** 2 for x, y in zip(ca, cb)) ** .5


# Names for the colours in prompts and logs (slicers only give hex codes).
# Each has the coloured square emoji closest to it.
_SQ = {'black': '⬛', 'white': '⬜', 'red': '🟥',
       'orange': '🟧', 'yellow': '🟨',
       'green': '🟩', 'blue': '🟦',
       'purple': '🟪', 'brown': '🟫'}
COLOR_NAMES = (
    ('Black', '000000', 'black'), ('Dark grey', '404040', 'black'),
    ('Grey', '808080', 'black'), ('Light grey', 'C0C0C0', 'white'),
    ('White', 'FFFFFF', 'white'), ('Red', 'E02020', 'red'),
    ('Dark red', '8B0000', 'red'), ('Pink', 'FF80C0', 'red'),
    ('Magenta', 'FF00FF', 'purple'), ('Purple', '7030A0', 'purple'),
    ('Orange', 'FF8000', 'orange'), ('Yellow', 'FFE000', 'yellow'),
    ('Gold', 'D4A017', 'yellow'), ('Beige', 'E8D8B0', 'brown'),
    ('Brown', '8B4513', 'brown'), ('Lime', '90E000', 'green'),
    ('Green', '20A040', 'green'), ('Dark green', '006400', 'green'),
    ('Olive', '808000', 'green'), ('Teal', '008080', 'blue'),
    ('Cyan', '00C8E0', 'blue'), ('Light blue', '80C0FF', 'blue'),
    ('Blue', '1E5AC8', 'blue'), ('Navy', '000080', 'blue'))


def _nearest_color(c):
    c = norm_color(c)
    if not c:
        return None
    r1, g1, b1 = [int(c[i:i + 2], 16) for i in (0, 2, 4)]
    best = None
    for entry in COLOR_NAMES:
        r2, g2, b2 = [int(entry[1][i:i + 2], 16) for i in (0, 2, 4)]
        rm = (r1 + r2) / 2.   # "redmean": closer to how eyes compare
        d = ((2 + rm / 256) * (r1 - r2) ** 2 + 4 * (g1 - g2) ** 2
             + (2 + (255 - rm) / 256) * (b1 - b2) ** 2)
        if best is None or d < best[0]:
            best = (d, entry)
    return best[1]


def color_name(c):
    e = _nearest_color(c)
    return e[0] if e else ''


def color_label(c):
    """'FF6A00' -> orange square + 'Orange #FF6A00'; '' when not set."""
    e = _nearest_color(c)
    return '%s %s #%s' % (_SQ[e[2]], e[0], norm_color(c)) if e else ''


def norm_material(s):
    return re.sub(r'[\s_]+', '-', (s or '').strip().upper())


def default_slot():
    return {'material': '', 'color': '', 'name': '', 'tube_length': 0.,
            # 'auto': a tool with the same filament; 'none': pause; or the
            # number of the tool the user chose (its colour may differ)
            'backup': 'auto',
            # '': the sensor named after the tool; 'none': fed past it; or a
            # sensor's full name
            'sensor': '',
            # The same for the filament motion sensor
            'motion': '',
            # mm kept back after a runout; None = the global margin
            'margin': None,
            # Ignore this tool's sensors: no pause, countdown or jam check
            'bypass': False}


def clean_slot(raw):
    s = default_slot()
    raw = raw or {}
    s['material'] = norm_material(raw.get('material', ''))
    s['color'] = norm_color(raw.get('color', ''))
    s['name'] = str(raw.get('name', '') or '')[:80]
    try:
        s['tube_length'] = max(0., float(raw.get('tube_length', 0) or 0))
    except (TypeError, ValueError):
        pass
    backup = raw.get('backup')
    if backup is None:
        # ToolSlots files have auto_reload instead
        backup = 'auto' if raw.get('auto_reload', True) else 'none'
    backup = str(backup).strip().lower().lstrip('t')
    s['backup'] = backup if backup == 'none' or backup.isdigit() else 'auto'
    for key in ('sensor', 'motion'):
        v = str(raw.get(key, '') or '').strip()
        s[key] = 'none' if v.lower() == 'none' else v
    s['bypass'] = bool(raw.get('bypass', False))
    try:
        m = raw.get('margin')
        s['margin'] = None if m in (None, '') else max(0., float(m))
    except (TypeError, ValueError):
        pass
    return s


def compare(want, slot, nozzle, present, tolerance):
    """Why `slot` can't print the filament `want` ([] = it can).

    want: {material, color, nozzle} from the G-code file.
    slot: clean_slot(); nozzle: the tool's nozzle_diameter (None = unknown);
    present: its sensor (None = no sensor). Fields the user left blank are
    not compared, so an unfilled slot never blocks a print."""
    problems = []
    if present is False:
        problems.append('no filament (sensor)')
    wm, sm = want.get('material', ''), slot.get('material', '')
    if wm and sm and norm_material(wm) != norm_material(sm):
        problems.append('material %s, file wants %s' % (sm, wm))
    wc, sc = norm_color(want.get('color')), norm_color(slot.get('color'))
    if wc and sc and color_distance(wc, sc) > tolerance:
        problems.append('loaded: %s' % color_label(sc))
    wn = want.get('nozzle')
    if wn and nozzle and abs(float(wn) - float(nozzle)) > 0.001:
        problems.append('nozzle %g mm, file wants %g mm' % (nozzle, wn))
    return problems


def same_filament(a, b, nozzle_a, nozzle_b, tolerance, any_color=False):
    """Can slot b stand in for slot a? Material and colour must be set and
    match; any_color leaves the colour out (the user chose the tool)."""
    if not a.get('material') or not b.get('material'):
        return False
    if norm_material(a['material']) != norm_material(b['material']):
        return False
    if not any_color and (
            not a.get('color') or not b.get('color')
            or color_distance(a['color'], b['color']) > tolerance):
        return False
    if nozzle_a and nozzle_b and abs(nozzle_a - nozzle_b) > 0.001:
        return False
    return True


def _split(value, sep):
    out = []
    for part in value.split(sep):
        part = part.strip()
        if len(part) >= 2 and part[0] == part[-1] == '"':
            part = part[1:-1]
        out.append(part)
    return out


def _floats(values):
    out = []
    for v in values:
        try:
            out.append(float(v))
        except ValueError:
            out.append(0.)
    return out


def parse_gcode_info(head, tail):
    """Filaments the slicer wrote into a G-code file.

    head/tail: text from the start and the end of the file. Returns
    {filaments: [{material, color, nozzle, temp, name}],
     used: [tool index, ...], used_from: 'header'|'usage'|'all'|'',
     printer: printer profile name}. The G-code's T<n> is filament n."""
    keys = {}
    for line in tail.splitlines():
        m = re.match(r'^;\s*([\w \[\]]+?)\s*=\s*(.*)$', line)
        if m:
            keys[m.group(1).strip()] = m.group(2).strip()
    types = _split(keys.get('filament_type', ''), ';') \
        if 'filament_type' in keys else []
    count = len(types)
    if not count:
        return {'filaments': [], 'used': [], 'used_from': '', 'printer': ''}
    colors = _split(keys.get('filament_colour')
                    or keys.get('extruder_colour', ''), ';')
    nozzles = _floats(_split(keys.get('nozzle_diameter', ''), ','))
    temps = _floats(_split(keys.get('nozzle_temperature', ''), ','))
    names = _split(keys.get('filament_settings_id', ''), ';')

    def at(lst, i, default):
        if i < len(lst) and lst[i] not in ('', None):
            return lst[i]
        # Single-value settings apply to every filament
        return lst[0] if len(lst) == 1 and lst[0] not in ('', None) \
            else default
    filaments = []
    for i in range(count):
        material = norm_material(types[i])
        filaments.append({
            'material': material,
            'color': norm_color(at(colors, i, '')),
            'nozzle': at(nozzles, i, 0.) or None,
            'temp': int(at(temps, i, 0.)),
            'name': at(names, i, ''),
        })
    used, used_from = [], ''
    # OrcaSlicer: "; filament: 1,3,2" in the header block (1-based)
    m = re.search(r'^;\s*filament:\s*([\d,\s]+)$', head, re.M)
    if m:
        used = sorted({int(x) - 1 for x in m.group(1).split(',')
                       if x.strip().isdigit() and int(x) > 0})
        used_from = 'header'
    else:
        usage = keys.get('filament used [mm]') or keys.get('filament used [g]')
        if usage:
            used = [i for i, v in enumerate(_floats(_split(usage, ',')))
                    if v > 0]
            used_from = 'usage'
    if not used_from:
        used, used_from = list(range(count)), 'all'
    used = [i for i in used if i < count]
    printer = keys.get('printer_settings_id', '').strip('"')
    return {'filaments': filaments, 'used': used, 'used_from': used_from,
            'printer': printer}


def plan_mapping(info, slots, nozzles, present, tolerance):
    """Which tool prints each filament the file uses.

    slots/nozzles/present: tool number -> clean_slot / nozzle_diameter /
    sensor (None = no sensor). First every filament some tool has goes to
    such a tool, swapping tools round when they are loaded in another order:
    the most matched, then the fewest moved, then tools the file doesn't
    use, then the closest colours. Two filaments share a tool only when they
    want the same thing. A filament no tool has then gets a tool left over
    with the same material and nozzle (its own if free, else the closest
    colour): one such filament is "the odd one out"; with two or more the
    user should map them (needs_mapping). Returns {rows: [{tool, want, use,
    problems, own_problems, guess}], mapping: {logical: physical} (changes
    only), ok, unmatched, needs_mapping}."""
    used = list(info.get('used', []))
    filaments = info.get('filaments', [])

    def check(n, want, tol=tolerance):
        return compare(want, slots[n], nozzles.get(n), present.get(n), tol)

    def alike(a, b):
        return (norm_material(a['material']) == norm_material(b['material'])
                and color_distance(a['color'], b['color']) <= tolerance)
    own = {n: check(n, filaments[n]) if n in slots else ['no tool %d' % n]
           for n in used}
    options = {}
    for n in used:
        want = filaments[n]
        # Another tool only when it has been set up: a blank slot passes
        # the check but nobody knows what is in it
        cands = [p for p in sorted(slots) if (p == n or slots[p]['material'])
                 and not check(p, want)]
        cands.sort(key=lambda p: (p != n, p in used,
                                  color_distance(slots[p]['color'],
                                                 want['color']), p))
        options[n] = cands + [None]     # None: no tool has it
    order = sorted(used, key=lambda n: len(options[n]))
    best = [None, None]
    steps = [0]

    def score(assign):
        missing = sum(1 for n in used if assign[n] is None)
        moved = sum(1 for n in used if assign[n] not in (None, n))
        borrowed = sum(1 for n in used if assign[n] not in (None, n)
                       and assign[n] in used)
        dist = sum(color_distance(slots[assign[n]]['color'],
                                  filaments[n]['color'])
                   for n in used if assign[n] is not None)
        return (missing, moved, borrowed, dist)

    def fits(assign, n, p):
        return p is None or all(alike(filaments[l], filaments[n])
                                for l, q in assign.items() if q == p)

    def search(i, assign):
        steps[0] += 1
        if steps[0] > 20000:
            return
        if i == len(order):
            sc = score(assign)
            if best[0] is None or sc < best[0]:
                best[0], best[1] = sc, dict(assign)
            return
        n = order[i]
        for p in options[n]:
            if fits(assign, n, p):
                assign[n] = p
                search(i + 1, assign)
                del assign[n]
    search(0, {})
    assigned = best[1] or {n: None for n in used}
    # Filaments no tool has: a free tool with the right material and nozzle
    unmatched = [n for n in used if assigned[n] is None]
    guessed = set()
    for n in unmatched:
        taken = set(p for p in assigned.values() if p is not None)
        free = [p for p in sorted(slots) if p not in taken
                and (p == n or slots[p]['material'])
                and not check(p, filaments[n], tol=1000.)]
        if not free:
            continue
        free.sort(key=lambda p: (p != n, color_distance(
            slots[p]['color'], filaments[n]['color']), p))
        assigned[n] = free[0]
        guessed.add(n)
    rows = []
    for n in used:
        use = assigned[n] if assigned[n] is not None else n
        if use == n:
            problems = own[n]
        elif n in guessed:
            problems = check(use, filaments[n])
        else:
            problems = []
        rows.append({'tool': n, 'want': filaments[n], 'use': use,
                     'problems': problems, 'own_problems': own[n],
                     'guess': n in guessed})
    mapping = {n: p for n, p in assigned.items() if p is not None and p != n}
    ok = not mapping and not any(r['problems'] for r in rows)
    return {'rows': rows, 'mapping': mapping, 'ok': ok,
            'unmatched': len(unmatched),
            'needs_mapping': len(unmatched) > 1}


def remaining_mm(tube_length, margin, pos_now, pos_at_trip):
    """Filament the tool may still push after its sensor tripped."""
    return tube_length - margin - (pos_now - pos_at_trip)


def parse_map(text):
    """'1:3,2:4' -> {1: 3, 2: 4}"""
    out = {}
    for part in (text or '').split(','):
        if ':' in part:
            a, b = part.split(':', 1)
            if a.strip().isdigit() and b.strip().isdigit():
                out[int(a)] = int(b)
    return out


# ---------------------------------------------------------------------------

class FilamentManager:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object('gcode')
        cfg_dir = os.path.dirname(os.path.realpath(
            self.printer.get_start_args()['config_file']))
        self.path = os.path.join(cfg_dir, 'filament_manager.json')
        # File of the separate ToolSlots add-on this came from
        self.old_path = os.path.join(cfg_dir, 'tool_slots.json')
        self.start_macro = config.get('print_start_macro',
                                      'PRINT_START').upper()
        self.start_tool_param = config.get('print_start_tool_param',
                                           'TOOL').upper()
        self.end_macro = config.get('print_end_macro', 'PRINT_END').upper()
        # Extrusion the motion sensor must stay stopped for before it counts
        # as a jam: covers a filament tail between the two sensors
        self.jam_confirm = config.getfloat('jam_confirm_length', 10.,
                                           minval=0.)
        gcode_macro = self.printer.load_object(config, 'gcode_macro')
        self.before_tmpl = gcode_macro.load_template(
            config, 'switch_before_gcode', '')
        self.after_tmpl = gcode_macro.load_template(
            config, 'switch_after_gcode', '')
        self.slots, self.settings = {}, {}
        self._load()
        # tool number -> extruder object name
        self.extruders = {}
        # full sensor name -> (runout_helper, its own runout_pause and
        # runout_gcode, put back while the sensor isn't ours)
        self.found = {}
        # tool number -> full name of its filament sensor
        self.sensors = {}
        # tool number -> full name of its filament motion sensor
        self.motions = {}
        # tool number -> E position when its motion sensor stopped
        self.stalled = {}
        # tools whose filament is stuck (cleared when it moves again)
        self.jams = set()
        # Another add-on that does the same job is loaded
        self.conflict = ''
        # tool number -> {'trip': E position when the sensor tripped or
        # None, 'empty': nothing left to print, 'handled': switch started}
        self.runout = {}
        # logical (G-code) tool -> physical tool, during a print
        self.map = {}
        self.used = None
        self.print_active = False
        self.suspended = 0
        self.switching = False
        self.orig_tool_cmds = {}
        self.events = []
        self.check = None
        # Choosing tools in Mainsail's prompt: {file, map, queue, pos}
        self.picking = None
        self.timer = self.reactor.register_timer(self._tick)
        self.printer.register_event_handler('klippy:connect', self._connect)
        self.printer.register_event_handler('klippy:ready', self._ready)
        for name, fn in (('FM_SET_SLOT', self.cmd_FM_SET_SLOT),
                         ('FM_SETTINGS', self.cmd_FM_SETTINGS),
                         ('FM_STATUS', self.cmd_FM_STATUS),
                         ('FM_CHECK', self.cmd_FM_CHECK),
                         ('FM_MAP', self.cmd_FM_MAP),
                         ('FM_TEST_RUNOUT', self.cmd_FM_TEST_RUNOUT),
                         ('FM_PICK', self.cmd_FM_PICK),
                         ('FM_CLOSE_PROMPT', self.cmd_FM_CLOSE_PROMPT)):
            self.gcode.register_command(name, fn,
                                        desc=getattr(self, 'cmd_%s_help'
                                                     % name))

    # ---- storage ----
    def _read_json(self, path):
        try:
            with open(path) as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except Exception:
            logging.exception('filament_manager: cannot read %s', path)
            return {}

    def _load(self):
        data, imported = self._read_json(self.path), False
        if data is None:
            data = self._read_json(self.old_path)
            imported = bool(data)
        data = data or {}
        self.slots = {int(k): clean_slot(v)
                      for k, v in (data.get('slots') or {}).items()
                      if str(k).isdigit()}
        st = data.get('settings') or {}
        self.settings = {
            # Off unless turned on, or carried over from ToolSlots
            'enabled': bool(st.get('enabled', imported)),
            'margin': float(st.get('margin', 50.)),
            'color_tolerance': float(st.get('color_tolerance', 60.)),
            'check_on_print': bool(st.get('check_on_print', True)),
            'auto_remap': bool(st.get('auto_remap', False)),
            # False: a tool that runs out always pauses the print
            'use_backup': bool(st.get('use_backup', True)),
            # 'pause' or 'warn' when a tool's filament is stuck
            'on_jam': 'warn' if st.get('on_jam') == 'warn' else 'pause',
        }

    def _save(self):
        data = {'version': 1, 'settings': self.settings,
                'slots': {str(k): v for k, v in sorted(self.slots.items())}}
        tmp = self.path + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, self.path)

    def _slot(self, n):
        return self.slots.get(n) or default_slot()

    # ---- startup ----
    def _connect(self):
        tc = self.printer.lookup_object('toolchanger', None)
        tools = getattr(tc, 'tools', None) if tc else None
        if tools:
            for t in tools.values():
                n = getattr(t, 'tool_number', -1)
                ext = getattr(t, 'extruder_name', None)
                if n is not None and n >= 0 and ext:
                    self.extruders[n] = ext
        else:
            for i in range(32):
                name = 'extruder%d' % i if i else 'extruder'
                if self.printer.lookup_object(name, None) is None:
                    break
                self.extruders[i] = name
        for module in SENSOR_TYPES:
            for full, obj in self.printer.lookup_objects(module):
                helper = getattr(obj, 'runout_helper', None)
                if helper is not None:
                    self.found[full] = (
                        helper, getattr(helper, 'runout_pause', False),
                        getattr(helper, 'runout_gcode', None))
                    self._hook_sensor(full, helper)
        if self.printer.lookup_object('tool_slots', None) is not None:
            self.conflict = 'tool_slots'
        self._assign_sensors()

    def _on(self):
        return self.settings['enabled'] and not self.conflict

    def _sensor_for(self, n, key='sensor'):
        want = self._slot(n)[key]
        if want == 'none':
            return None
        if want:
            return want if want in self.found else None
        # Not chosen: the one of its type named after the tool (FS0,
        # filament_t1, ...)
        module = SENSOR_TYPES[key == 'motion']
        for full in self.found:
            m = re.search(r'(\d+)$', full)
            if full.split()[0] == module and m and int(m.group(1)) == n:
                return full
        return None

    def _assign_sensors(self):
        old, self.sensors, self.motions = self.sensors, {}, {}
        # Sensors of bypassed tools: silenced, their own pause too
        muted = set()
        for n in self.extruders:
            full = self._sensor_for(n)
            motion = self._sensor_for(n, 'motion')
            if motion == full:
                motion = None
            if self._slot(n)['bypass']:
                muted.update(x for x in (full, motion) if x)
                full = motion = None
            if full is not None:
                self.sensors[n] = full
            if old.get(n) != full:
                self.runout.pop(n, None)
            if motion is not None:
                self.motions[n] = motion
        self.stalled, self.jams = {}, set()
        if self.conflict:
            return
        ours = set(self.sensors.values()) | set(self.motions.values()) \
            | muted if self._on() else ()
        for full, (helper, pause, gcode) in self.found.items():
            # The countdown decides when to switch or pause. Sensors that
            # no tool uses keep doing what their own config says.
            mine = full in ours
            helper.runout_pause = False if mine else pause
            helper.runout_gcode = None if mine else gcode

    def _hook_sensor(self, full, helper):
        orig = helper.note_filament_present

        def note_filament_present(eventtime, is_present, *args, **kw):
            before = helper.filament_present
            res = orig(eventtime, is_present, *args, **kw)
            if bool(is_present) != bool(before) and self._on():
                for n, name in list(self.sensors.items()):
                    if name == full:
                        self._sensor_edge(n, bool(is_present))
                for n, name in list(self.motions.items()):
                    if name == full:
                        self._motion_edge(n, bool(is_present))
            return res
        helper.note_filament_present = note_filament_present

    def _wrap(self, name, wrapper):
        orig = self.gcode.register_command(name, None)
        if orig is None:
            return None
        desc = getattr(self.gcode, 'gcode_help', {}).get(name)
        self.gcode.register_command(
            name, lambda gcmd: wrapper(orig, gcmd), desc=desc)
        return orig

    def _ready(self):
        if self.conflict:
            # Wrapping the same commands twice would map tools twice
            logging.warning('filament_manager: [tool_slots] is loaded too; '
                            'remove it from the config to use this')
            return
        for n in sorted(self.extruders):
            orig = self.gcode.register_command('T%d' % n, None)
            if orig is None:
                continue
            self.orig_tool_cmds[n] = orig
            self.gcode.register_command(
                'T%d' % n, lambda gcmd, n=n: self._tool_cmd(n, gcmd),
                desc='Select tool %d (the filament manager may use '
                     'another tool)' % n)
        self._wrap('M104', self._temp_cmd)
        self._wrap('M109', self._temp_cmd)
        self._wrap('SDCARD_PRINT_FILE', self._print_file)
        self._wrap(self.start_macro, self._start_macro)
        self._wrap(self.end_macro, self._end_macro)
        # Sensors that are empty now show up through _present(); their first
        # reading arrives just after startup, so nothing is marked here
        self.reactor.update_timer(self.timer, self.reactor.NOW)

    # ---- printer state ----
    def _now(self):
        return self.reactor.monotonic()

    def _print_state(self):
        ps = self.printer.lookup_object('print_stats', None)
        return ps.get_status(self._now())['state'] if ps else 'standby'

    def _extruder(self, n):
        name = self.extruders.get(n)
        return self.printer.lookup_object(name, None) if name else None

    def _nozzle(self, n):
        ext = self._extruder(n)
        return getattr(ext, 'nozzle_diameter', None)

    def _present(self, n):
        full = self.sensors.get(n)
        return bool(self.found[full][0].filament_present) if full else None

    def _ext_pos(self, n):
        ext = self._extruder(n)
        return getattr(ext, 'last_position', 0.) if ext else 0.

    def _heater(self, n):
        ext = self._extruder(n)
        return ext.get_heater() if ext else None

    def _target(self, n):
        h = self._heater(n)
        return h.get_status(self._now())['target'] if h else 0.

    def _set_temp(self, n, temp):
        h = self._heater(n)
        if h is not None:
            self.printer.lookup_object('heaters').set_temperature(h, temp)

    def _active_tool(self):
        tc = self.printer.lookup_object('toolchanger', None)
        if tc is not None:
            t = getattr(tc, 'active_tool', None)
            return t.tool_number if t is not None else -1
        name = self.printer.lookup_object('toolhead').get_extruder().get_name()
        for n, ext in self.extruders.items():
            if ext == name:
                return n
        return -1

    def _ext_index(self, n):
        name = self.extruders.get(n, '')
        m = re.match(r'^extruder(\d*)$', name)
        if not m:
            return None
        return int(m.group(1) or 0)

    def _mapping_on(self):
        return self._on() and self.print_active and not self.suspended

    def _resolve(self, logical):
        return self.map.get(logical, logical) if self._mapping_on() \
            else logical

    def _logicals_for(self, p):
        tools = self.used if self.used is not None else sorted(self.extruders)
        return [l for l in tools if self.map.get(l, l) == p]

    def _out(self, n):
        """The tool's sensor tripped, or it reads empty."""
        st = self.runout.get(n)
        return (bool(st and (st['empty'] or st['trip'] is not None))
                or self._present(n) is False)

    def _remaining(self, n):
        st = self.runout.get(n)
        if not st:
            # Empty without a trip seen (e.g. since startup): nothing to use
            return 0. if self._present(n) is False else None
        if st['empty']:
            return 0.
        if st['trip'] is None:
            return None
        return remaining_mm(self._slot(n)['tube_length'], self._margin(n),
                            self._ext_pos(n), st['trip'])

    def _margin(self, n):
        m = self._slot(n)['margin']
        return self.settings['margin'] if m is None else m

    # ---- jams ----
    def _motion_edge(self, n, moving, confirm=None):
        if moving:
            self.stalled.pop(n, None)
            if n in self.jams:
                self.jams.discard(n)
                self._event('T%d: filament moving again' % n)
            return
        # Only the tool that is printing should move. After a runout its
        # tail stops too; that's no jam.
        if (self._print_state() != 'printing' or self._active_tool() != n
                or n in self.runout or self._present(n) is False
                or self.switching or self.suspended):
            return
        self.stalled[n] = self._ext_pos(n) - (
            self.jam_confirm if confirm == 0 else 0.)
        self._kick()

    def _check_stalls(self):
        for n, pos in list(self.stalled.items()):
            if self._active_tool() != n:
                self.stalled.pop(n, None)
                continue
            if self._ext_pos(n) - pos < self.jam_confirm:
                continue
            self.stalled.pop(n, None)
            if n in self.runout or self._present(n) is False:
                continue        # the runout sensor saw the end: a runout
            self.jams.add(n)
            what = ('stopped moving' if self._present(n) is None else
                    'stopped moving while its runout sensor still sees '
                    'filament')
            if self.settings['on_jam'] == 'warn':
                self._event('T%d: filament %s, it may be stuck (warning '
                            'only)' % (n, what))
                continue
            self._event('T%d: filament %s, it looks stuck; pausing. Clear it '
                        'and resume.' % (n, what))
            self.reactor.register_callback(lambda e: self._pause())

    def _pause(self):
        pr = self.printer.lookup_object('pause_resume', None)
        if pr is not None:
            pr.send_pause_command()
        self.gcode.run_script('PAUSE\nM400')

    def _event(self, text):
        logging.info('filament_manager: %s', text)
        self.events = (self.events + [{'time': self._now(),
                                       'text': text}])[-EVENT_LIMIT:]
        self.gcode.respond_info('Filament: %s' % text)

    def _reload_from(self, n, any_color=False, empty=False):
        """Loaded tools with the same filament as tool n, best first
        (empty=True: the ones with the same filament that read empty)."""
        a = self._slot(n)
        tol = self.settings['color_tolerance']
        found = []
        for p in sorted(self.extruders):
            if p == n or self._out(p) != empty:
                continue
            b = self._slot(p)
            if not same_filament(a, b, self._nozzle(n), self._nozzle(p), tol,
                                 any_color):
                continue
            busy = bool(self._logicals_for(p)) and self.print_active
            found.append(((busy, color_distance(a['color'], b['color']), p),
                          p))
        return [p for _, p in sorted(found)]

    def _find_backup(self, n):
        """The tool that takes over when tool n runs out, or None."""
        choice = self._slot(n)['backup']
        if choice == 'none' or not self.settings['use_backup']:
            return None
        if choice != 'auto':
            # Chosen by the user: the colour may differ, the rest may not
            return int(choice) if int(choice) in self._reload_from(
                n, any_color=True) else None
        found = self._reload_from(n)
        return found[0] if found else None

    def _no_backup(self, n):
        choice = self._slot(n)['backup']
        if not self.settings['use_backup']:
            return 'backup tools are off in Settings'
        if choice == 'none':
            return 'T%d has no backup set' % n
        if choice != 'auto':
            return "its backup T%s can't take over" % choice
        return 'no other tool has the same filament and colour'

    def _reset_backup(self, n):
        """New filament in tool n: choices made for the old one are over.
        Returns the tools whose backup went back to 'auto'."""
        changed = []
        for p in set(self.extruders) | set(self.slots):
            b = self._slot(p)['backup']
            if (p == n and b != 'auto') or b == str(n):
                self.slots[p] = dict(self._slot(p), backup='auto')
                changed.append(p)
        return sorted(changed)

    # ---- runout ----
    def _sensor_edge(self, n, present):
        if present:
            if n in self.runout:
                self.runout.pop(n, None)
                msg = 'T%d: filament loaded' % n
                # A new spool: back to matching tools until chosen again
                changed = self._reset_backup(n)
                if changed:
                    self._save()
                    msg += '; backup of %s is the matching tool again' % (
                        ', '.join('T%d' % p for p in changed))
                self._event(msg)
            return
        self.runout[n] = {'trip': self._ext_pos(n), 'empty': False,
                          'handled': False}
        self.stalled.pop(n, None)
        self.jams.discard(n)
        tube = self._slot(n)['tube_length']
        printing = self._print_state() in ('printing', 'paused')
        if not printing:
            self._event('T%d: filament sensor is empty' % n)
            return
        in_use = bool(self._logicals_for(n))
        active = self._active_tool() == n
        rem = self._remaining(n)
        backup = self._find_backup(n)
        msg = 'T%d ran out at its sensor' % n
        if tube <= 0:
            msg += ' (no tube length set, so nothing is left to use)'
        elif rem is not None:
            msg += ', %.0f mm left before the switch' % max(rem, 0.)
        if not in_use:
            self._event(msg + '; this print does not use it')
            return
        if backup is None:
            self._event(msg + '; %s, the print will pause when it is used '
                        'up' % self._no_backup(n))
        elif active:
            temp = self._target(n)
            if temp > self._target(backup):
                self._set_temp(backup, temp)
            self._event(msg + '; T%d will take over (heating it now)'
                        % backup)
        else:
            # Not on the gantry: move its work to the backup right away
            # (the tail in the tube is left for later)
            self._move_work(n, backup)
            self._event(msg + '; T%d takes over its work' % backup)
        self._kick()

    def _move_work(self, a, b):
        for l in self._logicals_for(a):
            self.map[l] = b
        temp = self._target(a)
        if temp > self._target(b):
            self._set_temp(b, temp)
        self._set_temp(a, 0.)
        if a in self.runout:
            self.runout[a]['handled'] = True

    def _kick(self):
        self.reactor.update_timer(self.timer, self.reactor.NOW)

    def _tick(self, eventtime):
        if not self._on():
            return eventtime + 1.
        state = self._print_state()
        if state in ('printing', 'paused'):
            self.print_active = True
        elif self.print_active:
            self._print_finished()
        fast = bool(self.stalled)
        if state != 'printing':
            self.stalled = {}
        elif self.stalled:
            self._check_stalls()
        if state == 'printing' and not self.switching and not self.suspended:
            a = self._active_tool()
            st = self.runout.get(a)
            if st and not st['handled'] and self._logicals_for(a):
                rem = self._remaining(a)
                if rem is not None:
                    fast = True
                    if rem <= 0.:
                        st['handled'] = True
                        self.switching = True
                        self.reactor.register_callback(
                            lambda e, a=a: self._used_up(a))
        return eventtime + (0.25 if fast else 1.)

    def _used_up(self, a):
        try:
            b = self._find_backup(a)
            if b is None:
                self._event('T%d has used up its filament and %s; pausing. '
                            'Load it and resume.' % (a, self._no_backup(a)))
                pr = self.printer.lookup_object('pause_resume', None)
                if pr is not None:
                    pr.send_pause_command()
                self.gcode.run_script('PAUSE\nM400')
                return
            logicals = self._logicals_for(a)
            temp = self._target(a) or self._target(b)
            self._event('T%d has used up its filament; switching to T%d'
                        % (a, b))
            for l in logicals:
                self.map[l] = b
            heater = self.extruders.get(b)
            script = [self._render(self.before_tmpl, a, b, logicals[0], temp)]
            if temp > 0 and heater:
                script.append('SET_HEATER_TEMPERATURE HEATER=%s TARGET=%.1f'
                              % (heater, temp))
                script.append('TEMPERATURE_WAIT SENSOR=%s MINIMUM=%.1f'
                              % (heater, temp - 3.))
            script.append('T%d' % logicals[0])
            script.append(self._render(self.after_tmpl, a, b, logicals[0],
                                       temp))
            self.gcode.run_script('\n'.join(s for s in script if s.strip()))
            self._set_temp(a, 0.)
        except Exception as e:
            logging.exception('filament_manager: switch failed')
            self._event('switch failed: %s' % (e,))
        finally:
            self.switching = False

    def _render(self, tmpl, a, b, logical, temp):
        ctx = tmpl.create_template_context()
        ctx['params'] = {'FROM': a, 'TO': b, 'TOOL': logical, 'TEMP': temp}
        return tmpl.render(ctx)

    def _print_finished(self):
        if self.map:
            self._event('print ended; tool map cleared')
        self.map, self.used = {}, None
        self.print_active = False
        for st in self.runout.values():
            st['handled'] = False

    # ---- wrapped commands ----
    def _tool_cmd(self, n, gcmd):
        p = self._resolve(n)
        if self._mapping_on():
            if self._out(p):
                b = self._find_backup(p)
                rem = self._remaining(p)
                if b is not None:
                    self._move_work(p, b)
                    self._event('T%d is out of filament; T%d prints T%d'
                                % (p, b, n))
                    p = b
                elif rem is not None and rem <= 0.:
                    self._event('T%d is out of filament and %s; pausing. '
                                'Load it and resume.' % (p, self._no_backup(p)))
                    self.gcode.run_script_from_command('PAUSE')
        orig = self.orig_tool_cmds.get(p) or self.orig_tool_cmds[n]
        orig(gcmd)

    def _temp_cmd(self, orig, gcmd):
        t = gcmd.get_int('T', None, minval=0)
        if t is not None and self._mapping_on():
            p = self.map.get(t, t)
            idx = self._ext_index(p)
            if p != t and idx is not None:
                gcmd = self._with_params(gcmd, {'T': str(idx)})
        orig(gcmd)

    def _with_params(self, gcmd, changes):
        params = dict(gcmd.get_command_parameters())
        params.update(changes)
        cmd = gcmd.get_command()
        line = cmd + ''.join(
            (' %s=%s' if not re.match(r'^[A-Z]$', k) else ' %s%s')
            % (k, v) for k, v in params.items())
        return self.gcode.create_gcode_command(cmd, line, params)

    def _start_macro(self, orig, gcmd):
        # PRINT_START uses real tool numbers (it homes with T0); only the
        # tool it ends with is the print's first tool
        params = gcmd.get_command_parameters()
        tool = params.get(self.start_tool_param)
        if tool is not None and tool.isdigit():
            p = self._resolve(int(tool))
            if p != int(tool):
                gcmd = self._with_params(gcmd,
                                         {self.start_tool_param: str(p)})
        self.suspended += 1
        try:
            orig(gcmd)
        finally:
            self.suspended -= 1

    def _end_macro(self, orig, gcmd):
        self.suspended += 1
        try:
            orig(gcmd)
        finally:
            self.suspended -= 1

    def _print_file(self, orig, gcmd):
        if not self._on():
            orig(gcmd)
            return
        params = gcmd.get_command_parameters()
        filename = gcmd.get('FILENAME')
        confirmed = 'FM_CONFIRM' in params
        if confirmed:
            self.gcode.respond_raw('// action:prompt_end')
            self._unpend()
        mapping = parse_map(params.get('FM_MAP', ''))
        if not confirmed and self.settings['check_on_print']:
            try:
                result = self._check_file(filename)
            except Exception as e:
                logging.exception('filament_manager: check failed')
                self._event('could not check %s (%s); printing without the '
                            'check' % (filename, e))
                result = None
            if result is not None and not result['ok']:
                if result['mapping'] and self.settings['auto_remap'] \
                        and not any(r['problems'] for r in result['rows']):
                    mapping = result['mapping']
                else:
                    self._prompt(filename, result)
                    # ToolConfig shows its mapper while this is set
                    self.check['pending'] = True
                    return
            elif result is not None:
                mapping = result['mapping']
        clean = {k: v for k, v in params.items() if not k.startswith('FM_')}
        gcmd = self.gcode.create_gcode_command(
            gcmd.get_command(), 'SDCARD_PRINT_FILE FILENAME="%s"' % filename,
            clean)
        self.map = dict(mapping)
        self.used = self.check['used'] if self.check and \
            self.check.get('file') == filename else None
        for st in self.runout.values():
            st['handled'] = False
        if self.map:
            self._event('printing %s with %s' % (filename, ', '.join(
                'T%d on T%d' % kv for kv in sorted(self.map.items()))))
        orig(gcmd)
        self.print_active = True
        self._kick()

    # ---- print check ----
    def _check_file(self, filename):
        sd = self.printer.lookup_object('virtual_sdcard')
        path = os.path.join(sd.sdcard_dirname, filename.lstrip('/'))
        size = os.path.getsize(path)
        with open(path, 'rb') as f:
            head = f.read(HEAD_BYTES).decode('utf-8', 'replace')
            f.seek(max(0, size - TAIL_BYTES))
            tail = f.read().decode('utf-8', 'replace')
        info = parse_gcode_info(head, tail)
        slots = {n: self._slot(n) for n in self.extruders}
        nozzles = {n: self._nozzle(n) for n in self.extruders}
        present = {n: False if self._out(n) else self._present(n)
                   for n in self.extruders}
        if not info['filaments']:
            result = {'rows': [], 'mapping': {}, 'ok': True,
                      'note': 'no filament list in the file'}
        else:
            result = plan_mapping(info, slots, nozzles, present,
                                  self.settings['color_tolerance'])
        result.update({'file': filename, 'time': self._now(),
                       'used': info['used'], 'used_from': info['used_from'],
                       'printer': info['printer']})
        result['mapping'] = {str(k): v for k, v in result['mapping'].items()}
        self.check = result
        out = dict(result)
        out['mapping'] = {int(k): v for k, v in result['mapping'].items()}
        return out

    def _unpend(self):
        self.picking = None
        if self.check and self.check.get('pending'):
            self.check = dict(self.check, pending=False)

    def _slot_color(self, n):
        return color_label(self._slot(n)['color']) or 'colour not set'

    def _prompt(self, filename, result):
        if result.get('needs_mapping'):
            self._pick_start(filename, result)
            self._event('%s not started yet: %d colours aren\'t loaded; '
                        'choose a tool for each in the prompt'
                        % (filename, result['unmatched']))
            return
        raw = self.gcode.respond_raw
        raw('// action:prompt_begin ToolConfig: check the filaments')
        for r in result['rows']:
            want = self._want_text(r['want'])
            if r.get('guess'):
                line = 'T%d wants %s: not loaded, T%d (%s) prints it' % (
                    r['tool'], want, r['use'], self._slot_color(r['use']))
            elif r['use'] != r['tool']:
                line = 'T%d wants %s: T%d has it' % (r['tool'], want,
                                                     r['use'])
            elif r['problems']:
                line = 'T%d wants %s, %s' % (r['tool'], want,
                                             '; '.join(r['problems']))
            else:
                line = 'T%d wants %s: OK' % (r['tool'], want)
            raw('// action:prompt_text %s' % line.replace('|', '/'))
        name = filename.replace('"', '')
        if result['mapping']:
            m = ','.join('%d:%d' % kv for kv in sorted(
                result['mapping'].items()))
            label = 'Print with ' + ', '.join(
                'T%d→T%d' % kv for kv in sorted(
                    result['mapping'].items()))
            raw('// action:prompt_button %s|SDCARD_PRINT_FILE FILENAME="%s" '
                'FM_CONFIRM=1 FM_MAP=%s|primary' % (label, name, m))
        if result.get('unmatched'):
            raw('// action:prompt_button Choose the tools|FM_PICK START=1'
                '|secondary')
        raw('// action:prompt_button Print as sliced|SDCARD_PRINT_FILE '
            'FILENAME="%s" FM_CONFIRM=1|warning' % name)
        raw('// action:prompt_footer_button Cancel|FM_CLOSE_PROMPT|secondary')
        raw('// action:prompt_show')
        bad = [r for r in result['rows'] if r['problems'] or
               r['use'] != r['tool']]
        self._event('%s not started yet: %s. Choose in the prompt, or run '
                    'SDCARD_PRINT_FILE FILENAME="%s" FM_CONFIRM=1' % (
                        filename, '; '.join(
                            'T%d %s' % (r['tool'], '; '.join(r['problems'])
                                        or 'on T%d' % r['use'])
                            for r in bad), name))

    # ---- choosing tools in Mainsail's prompt ----
    def _pick_start(self, filename, result):
        rows = result['rows']
        queue = [r['tool'] for r in rows if r.get('guess') or r['problems']]
        self.picking = {'file': filename,
                        'map': {r['tool']: r['use'] for r in rows},
                        'queue': queue or [r['tool'] for r in rows],
                        'pos': 0}
        self._pick_prompt()

    def _row(self, logical):
        for r in (self.check or {}).get('rows', []):
            if r['tool'] == logical:
                return r
        return None

    def _pick_prompt(self):
        pk = self.picking
        raw = self.gcode.respond_raw
        name = pk['file'].replace('"', '')
        if pk['pos'] >= len(pk['queue']):
            return self._pick_summary()
        logical = pk['queue'][pk['pos']]
        r = self._row(logical)
        raw('// action:prompt_begin ToolConfig: choose a tool (%d of %d)'
            % (pk['pos'] + 1, len(pk['queue'])))
        raw('// action:prompt_text T%d wants %s. It isn\'t loaded: which '
            'tool should print it?' % (logical, self._want_text(r['want'])))
        # The buttons only say "T0 <square>" so they all come out the same
        # size (Mainsail sizes a button to its text)
        raw('// action:prompt_button_group_start')
        for p in sorted(self.extruders):
            e = _nearest_color(self._slot(p)['color'])
            label = 'T%d %s' % (p, _SQ[e[2]] if e else '❔')
            raw('// action:prompt_button %s|FM_PICK T=%d TOOL=%d|%s' % (
                label.replace('|', '/'), logical, p,
                'primary' if pk['map'].get(logical) == p else 'secondary'))
        raw('// action:prompt_button_group_end')
        raw('// action:prompt_button Print as sliced|SDCARD_PRINT_FILE '
            'FILENAME="%s" FM_CONFIRM=1|warning' % name)
        raw('// action:prompt_footer_button Cancel|FM_CLOSE_PROMPT|secondary')
        raw('// action:prompt_show')

    def _slot_short(self, n):
        s = self._slot(n)
        e = _nearest_color(s['color'])
        if self._out(n):
            tail = ' empty'
        else:
            tail = ''
        if e:
            return '%s %s%s' % (_SQ[e[2]], e[0], tail)
        return (s['material'] or 'not set') + tail

    def _pick_summary(self):
        pk = self.picking
        raw = self.gcode.respond_raw
        name = pk['file'].replace('"', '')
        tol = self.settings['color_tolerance']
        raw('// action:prompt_begin ToolConfig: print with these tools?')
        for logical in sorted(pk['map']):
            p = pk['map'][logical]
            r = self._row(logical)
            if r is None:
                continue
            line = 'T%d %s \u2192 T%d %s' % (logical, self._want_text(r['want']),
                                           p, self._slot_short(p))
            if p in self.extruders and compare(
                    r['want'], self._slot(p), self._nozzle(p),
                    False if self._out(p) else self._present(p), tol):
                line += ' (another colour)'
            raw('// action:prompt_text %s' % line.replace('|', '/'))
        mapping = {l: p for l, p in pk['map'].items() if l != p}
        cmd = 'SDCARD_PRINT_FILE FILENAME="%s" FM_CONFIRM=1' % name
        if mapping:
            cmd += ' FM_MAP=' + ','.join('%d:%d' % kv
                                         for kv in sorted(mapping.items()))
        raw('// action:prompt_button Print|%s|primary' % cmd)
        raw('// action:prompt_button Choose again|FM_PICK START=1|secondary')
        raw('// action:prompt_footer_button Cancel|FM_CLOSE_PROMPT|secondary')
        raw('// action:prompt_show')

    cmd_FM_PICK_help = ('Choose the tool for a filament in the print check '
                        'prompt: T= TOOL=, or START=1 to begin again')

    def cmd_FM_PICK(self, gcmd):
        if gcmd.get_int('START', 0):
            c = self.check
            if not c or not c.get('rows'):
                raise gcmd.error('Filament manager: no print check to choose for')
            result = dict(c, mapping={int(k): v
                                      for k, v in c['mapping'].items()})
            self._pick_start(c['file'], result)
            return
        if not self.picking:
            raise gcmd.error('Filament manager: start a print first')
        logical = gcmd.get_int('T', minval=0)
        tool = gcmd.get_int('TOOL', minval=0)
        if tool not in self.extruders:
            raise gcmd.error('Filament manager: no tool %d' % tool)
        pk = self.picking
        pk['map'][logical] = tool
        if logical in pk['queue']:
            pk['pos'] = pk['queue'].index(logical) + 1
        self._pick_prompt()

    @staticmethod
    def _want_text(w):
        """'<white square> White PLA #FFFFFF'"""
        e = _nearest_color(w.get('color'))
        if not e:
            return w.get('material') or '?'
        return '%s %s %s #%s' % (_SQ[e[2]], e[0], w.get('material') or '',
                                 norm_color(w['color']))

    # ---- commands ----
    cmd_FM_SET_SLOT_help = ('Set what is loaded in a tool: T= [MATERIAL=] '
                            '[COLOR=] [NAME=] [TUBE=] '
                            '[BACKUP=AUTO|NONE|<tool>] [SENSOR=AUTO|NONE|'
                            '<name>] [MOTION=AUTO|NONE|<name>] [MARGIN=mm|'
                            'DEFAULT] [BYPASS=0|1] [CLEAR=1]')

    def cmd_FM_SET_SLOT(self, gcmd):
        n = gcmd.get_int('T', minval=0)
        if n not in self.extruders:
            raise gcmd.error('Filament manager: no tool %d' % n)
        before = self._slot(n)
        slot = dict(before)
        if gcmd.get_int('CLEAR', 0):
            # What's loaded; the sensor and tube stay where they are
            slot = dict(default_slot(), sensor=before['sensor'],
                        motion=before['motion'], margin=before['margin'],
                        bypass=before['bypass'],
                        tube_length=before['tube_length'])
        for key, param in (('material', 'MATERIAL'), ('color', 'COLOR'),
                           ('name', 'NAME'),
                           ('tube_length', 'TUBE')):
            v = gcmd.get(param, None)
            if v is not None:
                slot[key] = v
        for key, param in (('sensor', 'SENSOR'), ('motion', 'MOTION')):
            v = gcmd.get(param, None)
            if v is not None:
                slot[key] = self._sensor_param(gcmd, v)
        bypass = gcmd.get_int('BYPASS', None)
        if bypass is not None:
            slot['bypass'] = bool(bypass)
        margin = gcmd.get('MARGIN', None)
        if margin is not None:
            # blank or DEFAULT: the global margin
            slot['margin'] = None if margin.strip().upper() in (
                '', 'DEFAULT') else margin
        backup = gcmd.get('BACKUP', None)
        if backup is not None:
            backup = backup.strip().lower().lstrip('t')
            if backup not in ('auto', 'none') and not (
                    backup.isdigit() and int(backup) in self.extruders
                    and int(backup) != n):
                raise gcmd.error('Filament manager: BACKUP must be AUTO, '
                                 'NONE or another tool')
        slot = clean_slot(slot)
        self.slots[n] = slot
        if any(slot[k] != before[k] for k in FILAMENT_FIELDS):
            self._reset_backup(n)     # a different filament
        if backup is not None:
            self.slots[n] = dict(self._slot(n), backup=backup)
        self._save()
        keys = ('sensor', 'motion', 'bypass')
        if any(slot[k] != before[k] for k in keys):
            self._assign_sensors()
        if slot['bypass'] != before['bypass']:
            self._event('T%d: filament sensor %s' % (
                n, 'bypassed, no runout or jam pauses' if slot['bypass']
                else 'back on'))
        gcmd.respond_info('Filament manager: T%d = %s' % (n, self._describe(n)))

    def _sensor_param(self, gcmd, name):
        low = name.strip().lower()
        if low in ('', 'auto'):
            return ''
        if low == 'none':
            return 'none'
        for full in self.found:
            if low in (full.lower(), full.split()[-1].lower()):
                return full
        raise gcmd.error('Filament manager: no filament sensor %s (found: %s)'
                         % (name, ', '.join(self.found) or 'none'))

    cmd_FM_SETTINGS_help = ('Filament manager settings: [ENABLE=0|1] '
                            '[MARGIN=mm] '
                            '[COLOR_TOLERANCE=0-441] [CHECK=0|1] '
                            '[AUTO_REMAP=0|1] [USE_BACKUP=0|1] '
                            '[JAM=PAUSE|WARN]')

    def cmd_FM_SETTINGS(self, gcmd):
        s = self.settings
        enable = gcmd.get_int('ENABLE', None)
        if enable is not None and bool(enable) != s['enabled']:
            if self.conflict:
                raise gcmd.error('Filament manager: [tool_slots] does the '
                                 'same job; remove it from the config first')
            if self._print_state() in ('printing', 'paused'):
                raise gcmd.error("Filament manager: can't be turned on or "
                                 'off during a print')
            s['enabled'] = bool(enable)
            self.runout, self.map, self.used = {}, {}, None
            self.print_active = False
            self._unpend()
            self._assign_sensors()
        s['margin'] = gcmd.get_float('MARGIN', s['margin'], minval=0.)
        s['color_tolerance'] = gcmd.get_float(
            'COLOR_TOLERANCE', s['color_tolerance'], minval=0.)
        s['check_on_print'] = bool(gcmd.get_int('CHECK',
                                                int(s['check_on_print'])))
        s['auto_remap'] = bool(gcmd.get_int('AUTO_REMAP',
                                            int(s['auto_remap'])))
        s['use_backup'] = bool(gcmd.get_int('USE_BACKUP',
                                            int(s['use_backup'])))
        jam = gcmd.get('JAM', s['on_jam']).strip().lower()
        if jam not in ('pause', 'warn'):
            raise gcmd.error('Filament manager: JAM must be PAUSE or WARN')
        s['on_jam'] = jam
        self._save()
        gcmd.respond_info('Filament manager %s: margin %.0f mm, colour '
                          'tolerance %.0f, '
                          'check before print %s, auto remap %s' % (
                              'on' if s['enabled'] else 'off',
                              s['margin'], s['color_tolerance'],
                              'on' if s['check_on_print'] else 'off',
                              'on' if s['auto_remap'] else 'off'))

    def _describe(self, n):
        s = self._slot(n)
        parts = [s['material'] or '(no material set)']
        if s['color']:
            parts.append('#' + s['color'])
        if s['name']:
            parts.append(s['name'])
        parts.append('tube %.0f mm' % s['tube_length'] if s['tube_length']
                     else 'tube length not set')
        return ', '.join(parts)

    cmd_FM_STATUS_help = 'Show the tool slots, runouts and tool map'

    def cmd_FM_STATUS(self, gcmd):
        lines = []
        for n in sorted(self.extruders):
            line = 'T%d: %s' % (n, self._describe(n))
            present = self._present(n)
            if present is not None:
                line += '; sensor %s' % ('loaded' if present else 'empty')
            rem = self._remaining(n)
            if rem is not None:
                line += '; %.0f mm left' % max(rem, 0.)
            b = self._find_backup(n)
            line += '; backup %s' % ('none' if b is None else 'T%d' % b)
            lines.append(line)
        if self.map:
            lines.append('Map: ' + ', '.join('T%d -> T%d' % kv
                                             for kv in sorted(
                                                 self.map.items())))
        gcmd.respond_info('\n'.join(lines))

    cmd_FM_CHECK_help = 'Compare a G-code file\'s filaments with the slots'

    def cmd_FM_CHECK(self, gcmd):
        filename = gcmd.get('FILENAME')
        try:
            r = self._check_file(filename)
        except OSError as e:
            raise gcmd.error('Filament manager: cannot read %s: %s' % (filename, e))
        if not r['rows']:
            gcmd.respond_info('Filament manager: %s has no filament list' % filename)
            return
        lines = []
        for row in r['rows']:
            w = row['want']
            s = 'T%d %s' % (row['tool'], self._want_text(w))
            if row['use'] != row['tool']:
                s += ' -> T%d' % row['use']
            if row['problems']:
                s += ': ' + '; '.join(row['problems'])
            lines.append(s)
        gcmd.respond_info('Filament check %s: %s\n%s' % (
            filename, 'OK' if r['ok'] else 'needs attention',
            '\n'.join(lines)))

    cmd_FM_MAP_help = ('Print G-code tool T with another tool: T= TO=, or '
                       'RESET=1')

    def cmd_FM_MAP(self, gcmd):
        if gcmd.get_int('RESET', 0):
            self.map = {}
            gcmd.respond_info('Filament manager: tool map cleared')
            return
        t = gcmd.get_int('T', minval=0)
        to = gcmd.get_int('TO', minval=0)
        if to not in self.extruders:
            raise gcmd.error('Filament manager: no tool %d' % to)
        if to == t:
            self.map.pop(t, None)
        else:
            self.map[t] = to
        gcmd.respond_info('Filament manager: G-code T%d is printed with T%d' % (t, to))

    cmd_FM_TEST_RUNOUT_help = ('Act as if tool T\'s filament sensor went '
                               'empty (EMPTY=0 for loaded again); '
                               'SENSOR=MOTION: as if its motion sensor '
                               'stopped (a jam)')

    def cmd_FM_TEST_RUNOUT(self, gcmd):
        n = gcmd.get_int('T', minval=0)
        if n not in self.extruders:
            raise gcmd.error('Filament manager: no tool %d' % n)
        if gcmd.get('SENSOR', 'RUNOUT').upper() == 'MOTION':
            # As if its motion sensor stopped (or moved again with
            # EMPTY=0); counts as a jam at once
            if n not in self.motions:
                raise gcmd.error('Filament manager: T%d has no motion sensor'
                                 % n)
            self._motion_edge(n, not gcmd.get_int('EMPTY', 1), confirm=0)
            return
        self._sensor_edge(n, not gcmd.get_int('EMPTY', 1))

    cmd_FM_CLOSE_PROMPT_help = 'Close the print check prompt'

    def cmd_FM_CLOSE_PROMPT(self, gcmd):
        gcmd.respond_raw('// action:prompt_end')
        self._unpend()
        gcmd.respond_info('Filament manager: print not started')

    # ---- status ----
    def get_status(self, eventtime):
        slots = {}
        for n in sorted(self.extruders):
            s = dict(self._slot(n))
            rem = self._remaining(n)
            st = self.runout.get(n) or {}
            s.update({
                'extruder': self.extruders[n],
                'nozzle': self._nozzle(n),
                'sensor': self.sensors.get(n, ''),
                'sensor_choice': self._slot(n)['sensor'],
                'motion': self.motions.get(n, ''),
                'motion_choice': self._slot(n)['motion'],
                'moving': (bool(self.found[self.motions[n]][0]
                                .filament_present)
                           if n in self.motions else None),
                'jam': n in self.jams,
                # Its sensors, also while bypassed
                'sensor_found': self._sensor_for(n) or '',
                'motion_found': self._sensor_for(n, 'motion') or '',
                'margin_mm': self._margin(n),
                'present': self._present(n),
                'runout': bool(st),
                'remaining': None if rem is None else round(max(rem, 0.)),
                # takes over now; loaded tools the user can choose; the
                # ones that match, best first
                'backup_tool': self._find_backup(n),
                'backup_choices': self._reload_from(n, any_color=True),
                'matches': self._reload_from(n),
                'matches_empty': self._reload_from(n, empty=True),
            })
            slots[str(n)] = s
        return {
            'version': VERSION,
            'conflict': self.conflict,
            'sensors': [{'name': full, 'present': bool(h[0].filament_present)}
                        for full, h in sorted(self.found.items())],
            'slots': slots,
            'settings': dict(self.settings),
            'map': {str(k): v for k, v in self.map.items()},
            'print_active': self.print_active,
            'check': self.check,
            'events': list(self.events),
        }


def load_config(config):
    return FilamentManager(config)
